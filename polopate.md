# foto-recog — návod po lopate (PowerShell)

Krok-po-kroku ako rozbehnúť projekt na Windows v PowerShelli.

## 1. Otvor PowerShell v projekte

```powershell
cd "C:\opt\OneDrive - ARBES Technologies, a.s\Personal\ai\202604-kurz\homework\homework-2\foto-recog"
```

## 2. Oprav venv (existujúce inštalovanie ukazuje na zlú OneDrive cestu)

```powershell
Remove-Item -Recurse -Force .venv
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Po `Activate.ps1` ti pred promptom pribudne `(.venv)`. Ak `Activate.ps1` zahlási execution-policy chybu, jednorazovo:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

## 3. Overenie že to ide (rýchly test)

```powershell
pytest -q
```

Malo by ti to ukázať zelené testy pre `test_subject_parser.py` a `test_photo_io.py`.

## 4. Skontroluj `.env`

Otvor `C:\opt\OneDrive - ARBES Technologies, a.s\Personal\ai\202604-kurz\homework\homework-2\foto-recog\.env` a uisti sa, že:

- `ANTHROPIC_API_KEY` — máš platný kľúč z https://console.anthropic.com
- `IMAP_HOST` / `IMAP_USER` / `IMAP_PASSWORD` — funkčné prihlásenie. Pre **Gmail**:
  - `IMAP_HOST=imap.gmail.com`, `IMAP_PORT=993`
  - `IMAP_PASSWORD` MUSÍ byť **App Password** (nie obyčajné heslo) — vygeneruj na https://myaccount.google.com/apppasswords (vyžaduje zapnuté 2FA)
  - V Gmaile musí byť IMAP zapnutý: Settings → Forwarding and POP/IMAP → Enable IMAP
- `IMAP_FOLDER=Inbox/fotopasca` — tento priečinok **musí existovať** v mailboxe a musia v ňom byť maily s fotkou v prílohe a subjectom typu `May 11 2026 12:48:13, F3 S378`. Ak ho nemáš, vytvor ho v Gmail webe a presuň tam pár testovacích mailov.

## 5. Spusti

```powershell
foto-recog
```

alebo ekvivalentne:

```powershell
python -m foto_recog
```

Čo uvidíš v termináli:

- `supervisor | starting foto-recog; fotopasca=... humanactivity=... state=...`
- `mail_ingestor | starting; poll every 60s, folder=Inbox/fotopasca`
- `human_detector | starting; poll every 30s, threshold=0.60, model=claude-sonnet-4-6`
- ďalej log po každej iterácii (uložené fotky, klasifikácie)

Zastav cez **Ctrl+C** — počká, kým aktuálna iterácia doběhne.

## 6. Kde uvidíš výsledky

Behom behu sa naplnia:

```
foto-recog\data\fotopasca\20260511\124813_f3-s378_IMG_xxx.jpg     ← Agent 1
foto-recog\data\humanactivity\20260511\124813_f3-s378_IMG_xxx.jpg ← Agent 2 (len ak detekoval človeka)
foto-recog\data\humanactivity\20260511\124813_f3-s378_IMG_xxx.jpg.json ← verdikt modelu
foto-recog\state\mail-ingestor.state.json    ← pozícia v IMAPe (UID)
foto-recog\state\human-detector.state.json   ← posledná spracovaná fotka
```

## 7. Keď chceš začať odznova

```powershell
Remove-Item -Recurse -Force .\data, .\state
```

Po reštarte sa stiahnu všetky maily z `Inbox/fotopasca` od UID 0.

## Časté zádrhy

- **`config error: Missing required environment variable: ...`** → niečo chýba v `.env`, alebo si nespustil `foto-recog` z priečinka, kde `.env` leží. Spúšťaj z `foto-recog\`.
- **`AUTHENTICATIONFAILED`** → Gmail nepusti obyčajné heslo, potrebuješ App Password (bod 4).
- **`Folder ... does not exist`** → vytvor `Inbox/fotopasca` v mailboxe alebo zmeň `IMAP_FOLDER` v `.env` na existujúci.
- **`anthropic.AuthenticationError`** → zlý `ANTHROPIC_API_KEY`.
- **Nedeje sa nič dlho** → mail-ingestor poolne každých 60s, detector každých 30s. Buď trpezlivý alebo zníž intervaly v `.env`.
