# (留)软件2519 · 成绩查询

A one-page grade lookup for our class. A student enters their **学号** and their
**name**, and sees their own transcript and class ranking — nobody else's.

Everything is static, so it runs on GitHub Pages for free. There's no server and
no database.

---

## Deploy

1. Make a **public** repo (Pages is free on public repos).
2. Upload `index.html` to the root. That file is the whole site.
3. **Settings → Pages → Source: `Deploy from a branch` → `main` / `(root)`.**
4. Wait ~1 minute. It's live at `https://<your-username>.github.io/<repo>/`.

You do **not** need to upload `build.py`, `template.html`, or the source PDF/XLSX
for the site to work. See the warning below before you even think about it.

## 🚨 Never commit the source PDF or XLSX

`南京工业职业技术大学成绩单-*.pdf` and `2025-2026学年成绩排名-*.xlsx` contain
**everyone's grades in plaintext**. Push either one to a public repo and the whole
class's results are on the open internet, permanently, in Google, and still in the
git history even after you delete the file.

`index.html` is safe to publish. The raw files are not. The included `.gitignore`
blocks them — keep it.

---

## How the privacy works

Each student's record is encrypted separately with **AES-256-GCM**. The key is
derived from that student's own `学号 + 姓名` with **PBKDF2-SHA256, 200,000
rounds**. Decryption happens in the browser via the Web Crypto API.

So `index.html` contains no readable names, IDs, or scores — only 26 encrypted
blobs. `Ctrl+U` on the live page shows nothing. Google can't index the grades.
Enter the wrong name and the blob simply fails to decrypt; there is no "compare
the password and decide" step to bypass, because the password *is* the key.

A login costs about 100 ms. That's the 200,000 PBKDF2 rounds, and it's deliberate:
it also makes offline guessing 200,000× slower.

### The honest limitation

**A name is not a secret from your classmates.** Everyone in 2519 knows everyone's
name and 学号. So this stops strangers, search engines, and casual `view-source`
snooping — it does **not** stop a classmate who decides to look up someone else.

If you want real per-person privacy, give each student a random passcode instead:

```bash
# passwords.csv  →  学号,password
250922D113,7hK2wQ
250922D114,pM9xR4
...

python build.py transcript.pdf ranking.xlsx passwords.csv
```

Then send each person their own code (Telegram DM, one at a time). Same site, same
build, real privacy. The build refuses to run if the CSV misses anyone.

---

## Rebuilding (next semester)

```bash
pip install pdfplumber openpyxl cryptography
python build.py 成绩单.pdf 成绩排名.xlsx
```

That reads both exports, merges them per student, encrypts, and writes a fresh
`index.html`. It prints the credential list at the end. Edit the design in
`template.html` — the build just drops the encrypted data into the
`/*__DATA__*/` placeholder.

The build fails loudly rather than silently shipping bad data: it warns if a
student appears in only one of the two files, and if a transcript page has no
totals line.

### Testing locally

```bash
python -m http.server 8000
# then open http://localhost:8000
```

**Don't just double-click `index.html`.** Web Crypto only runs in a secure context
(`https://` or `localhost`), so from a `file://` URL the page can't decrypt
anything. GitHub Pages is https, so the live site is fine.

---

## Notes on the data

- Data comes from the two 教务处 exports dated **2026-07-17**: the transcript PDF
  and the ranking sheet. 26 students, 16 required courses, 55 credits, 880 hours.
- **The two files disagree on 平均学分成绩**, and the page shows both rather than
  picking one. The ranking sheet counts a failed course as **0**; the transcript
  counts the **mark you actually got**. This only affects the 6 students with a
  failed course — e.g. KARIMOV: transcript 80.38, sheet 76.30. Verified against
  both files, it's not a bug in the parser.
- 缺考 (absent) shows as 缺考 on the transcript and as 0 in the ranking sheet.
  Both are displayed as issued.
- The page carries a **非官方 / UNOFFICIAL** stamp on purpose. This is a
  student-built tool, not a document from the 教务处 — don't let anyone submit a
  screenshot of it as an official transcript.
- The page is `noindex, nofollow`, so search engines skip it even though the repo
  is public.

## Files

| | |
|---|---|
| `index.html` | The site. This is the only file you need to deploy. |
| `template.html` | Design source — HTML/CSS/JS with a `/*__DATA__*/` placeholder. |
| `build.py` | Parses the PDF + XLSX, encrypts, writes `index.html`. |
| `.gitignore` | Keeps the raw grade exports out of git. |
