#!/usr/bin/env python3
"""
Builds index.html for the (留)软件2519 grade lookup.

Reads the transcript PDF + ranking XLSX exported by 教务处, encrypts each
student's record under their own 学号 + 姓名, and writes a single static
index.html you can drop straight into a GitHub Pages repo.

Nobody's grades appear in the output in plaintext — every record is
AES-256-GCM encrypted, and the key is derived from that student's own
ID + name via PBKDF2. Wrong name -> the blob simply won't decrypt.

Usage:
    pip install pdfplumber openpyxl cryptography
    python build.py transcript.pdf ranking.xlsx [passwords.csv]

By default each student's password is their own name, as printed on the
transcript. That is convenient but it is NOT a secret from classmates —
anyone in 2519 knows everyone's name and ID. To give people real privacy,
pass a CSV of `学号,password` as a third argument and hand out the codes
yourself:

    250922D113,7hK2wQ
    250922D114,pM9xR4
"""

import base64, json, os, re, subprocess, sys, tempfile
from openpyxl import load_workbook
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

ITERATIONS = 200_000  # PBKDF2 rounds. Higher = slower to brute force, slower to log in.

HDR = re.compile(
    r"年级：(\S+)\s+学院：(\S+)\s+专业：(\S+)\s*\n"
    r"学号：(\S+)\s+姓名：(.+?)\s+班级：(\S+)\s+性别：(\S+)"
)
SEM = re.compile(r"(\d{4}-\d{4})学年(\d)学期")
CRS = re.compile(r"^(\S.*?)\s{2,}(必修|选修|限选)\s+(初修|补考|重修)\s+(\d+)\s+(\S+)\s*$")
FOOT = re.compile(
    r"总学时数：(\S+)\s+总学分数：(\S+)\s+平均分数：(\S+)\s+平均学分成绩：(\S+)\s+平均学分绩点：(\S+)"
)
PDATE = re.compile(r"打印日期：(\S+)")


def norm(s):
    """Same normalisation the browser does, so keys match."""
    import unicodedata
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(s)).strip()).upper()


def read_pdf(path):
    """Extract layout-preserving text. Falls back to pdfplumber if pdftotext is absent."""
    try:
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
            out = f.name
        subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", path, out], check=True)
        return open(out, encoding="utf-8").read()
    except (FileNotFoundError, subprocess.CalledProcessError):
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            return "\f".join(p.extract_text(layout=True) or "" for p in pdf.pages)


def parse_transcripts(text):
    out = {}
    for page in text.split("\f"):
        h = HDR.search(page)
        if not h:
            continue
        grade, college, major, sid, name, klass, gender = (x.strip() for x in h.groups())

        semesters, cur = [], None
        for line in page.split("\n"):
            s = SEM.search(line)
            if s and not CRS.match(line.strip()):
                cur = {"term": f"{s.group(1)} 学年 第{s.group(2)}学期", "courses": []}
                semesters.append(cur)
                continue
            m = CRS.match(line.rstrip())
            if m and cur is not None:
                cur["courses"].append({
                    "name": m.group(1).strip(), "type": m.group(2),
                    "attempt": m.group(3), "credits": int(m.group(4)), "score": m.group(5),
                })

        f = FOOT.search(page)
        if not f:
            print(f"  !! no totals line for {sid}", file=sys.stderr)
            continue
        d = PDATE.search(page)
        out[sid] = {
            "id": sid, "name": name, "class": klass, "gender": gender,
            "grade": grade, "college": college, "major": major,
            "semesters": semesters,
            "totalHours": f.group(1), "totalCredits": f.group(2),
            "avgScore": f.group(3), "avgCreditScore": f.group(4), "avgGpa": f.group(5),
            "printDate": d.group(1) if d else "",
        }
    return out


def parse_rankings(path):
    wb = load_workbook(path, data_only=True)
    ws = wb.active
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    i = next(n for n, r in enumerate(rows) if r and r[0] == "序号")
    header = [str(c).strip() if c is not None else "" for c in rows[i]]

    def col(label):
        t = label.replace(" ", "")
        for n, h in enumerate(header):
            if h.replace(" ", "").replace("\n", "") == t:
                return n
        raise KeyError(f"column {label!r} not found in the ranking sheet")

    C = {k: col(k) for k in ["排名", "学号", "修读课 程门数", "未通过 门数", "获得 总学分",
                             "平均分", "绩点", "平均学分成绩", "平均学分绩点",
                             "班级 排名", "专业 排名", "备注"]}
    out = {}
    for r in rows[i + 3:]:
        if not r or not r[C["学号"]]:
            continue
        out[str(r[C["学号"]]).strip()] = {
            "rank": r[C["排名"]], "classRank": r[C["班级 排名"]], "majorRank": r[C["专业 排名"]],
            "coursesTaken": r[C["修读课 程门数"]], "coursesFailed": r[C["未通过 门数"]],
            "creditsEarned": r[C["获得 总学分"]], "avgScore": r[C["平均分"]],
            "gradePoints": r[C["绩点"]], "avgCreditScore": r[C["平均学分成绩"]],
            "avgCreditGpa": r[C["平均学分绩点"]], "note": r[C["备注"]] or "",
        }
    return out


def encrypt(students, pwmap=None):
    import hashlib
    recs = {}
    for s in students:
        secret = pwmap[s["id"]] if pwmap else s["name"]
        pw = (norm(s["id"]) + "\u001f" + norm(secret)).encode()
        salt, iv = os.urandom(16), os.urandom(12)
        key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt,
                         iterations=ITERATIONS).derive(pw)
        blob = json.dumps(s, ensure_ascii=False, separators=(",", ":")).encode()
        ct = AESGCM(key).encrypt(iv, blob, None)
        lookup = hashlib.sha256(norm(s["id"]).encode()).hexdigest()[:16]
        if lookup in recs:
            raise SystemExit(f"duplicate student ID: {s['id']}")
        recs[lookup] = {"s": base64.b64encode(salt).decode(),
                        "iv": base64.b64encode(iv).decode(),
                        "c": base64.b64encode(ct).decode()}
    return {"it": ITERATIONS, "r": recs}


def read_passwords(path, ids):
    """CSV of `学号,password`. Must cover every student, or the build fails."""
    import csv
    pwmap = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        for n, row in enumerate(csv.reader(f), 1):
            if not row or not row[0].strip() or row[0].strip().startswith("#"):
                continue
            if len(row) < 2 or not row[1].strip():
                sys.exit(f"{path}:{n}: expected `学号,password`")
            pwmap[row[0].strip()] = row[1].strip()
    missing = ids - set(pwmap)
    if missing:
        sys.exit(f"{path}: no password for {', '.join(sorted(missing))}")
    return pwmap


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    pdf_path, xlsx_path = sys.argv[1], sys.argv[2]
    pw_path = sys.argv[3] if len(sys.argv) == 4 else None

    transcripts = parse_transcripts(read_pdf(pdf_path))
    rankings = parse_rankings(xlsx_path)
    print(f"transcript pages: {len(transcripts)}   ranking rows: {len(rankings)}")

    for sid in set(transcripts) ^ set(rankings):
        print(f"  !! {sid} appears in only one of the two files — skipped", file=sys.stderr)

    students = [{**transcripts[sid], "ranking": rankings[sid], "classSize": len(rankings)}
                for sid in transcripts if sid in rankings]
    students.sort(key=lambda s: s["ranking"]["rank"])

    counts = {sum(len(x["courses"]) for x in s["semesters"]) for s in students}
    print(f"merged: {len(students)} students · {counts} courses each")

    pwmap = read_passwords(pw_path, {s["id"] for s in students}) if pw_path else None

    html = open("template.html", encoding="utf-8").read()
    if "/*__DATA__*/" not in html:
        sys.exit("template.html is missing the /*__DATA__*/ placeholder")
    html = html.replace("/*__DATA__*/",
                        json.dumps(encrypt(students, pwmap), separators=(",", ":")))
    open("index.html", "w", encoding="utf-8").write(html)
    print(f"wrote index.html · {len(html)/1024:.0f} KB · {ITERATIONS:,} PBKDF2 rounds")

    print(f"\ncredentials ({'from ' + pw_path if pwmap else 'name-as-password'}, "
          f"case-insensitive):")
    for s in students:
        print(f"  {s['id']}  {pwmap[s['id']] if pwmap else s['name']}")


if __name__ == "__main__":
    main()
