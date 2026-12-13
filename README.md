# StudyFlow — Interactive Study Planner

A customizable, full-stack study planner built with Python (stdlib HTTP server + SQLite) and a Gen-Z tactile animated web UI — adaptable to **any exam, degree, coding prep, or personal learning goal**.

See [GUIDE.md](GUIDE.md) for a complete feature walkthrough (also available inside the app via the **Guide** button and inside **Notes Vault → Start Here — Guide**).

## Key Features

- **Secure Account Access**: Google sign-in or immediate email/StudyFlow-password sign-up, expiring password-reset links, and safe account linking to share one planner across both sign-in methods.
- **Custom Branding & Starter Templates**: Rename your workspace & target goal anytime, or switch between *General Study*, *Competitive Exams*, *Tech & Placement Prep*, and *Blank Custom Slate* templates.
- **Colourful Timetable Grid**: Edit mode with a custom **Time Slot Picker** (no native browser popups), subject colours, and vibrant View mode with today's column highlighted.
- **3-Tier Goals Tracker**: Daily, Weekly, and Monthly goals with checkboxes, progress bars, and subject tags.
- **Priority To-Do List**: High/Medium/Low priority tasks with due dates and quick completion.
- **Folder-Based Notes Vault**: Nested folders, Markdown note editor, drag-and-drop file upload (PDFs, handwritten note photos, docs), in-app preview, search, and downloads.
- **Custom Focus Timer (`HH:MM:SS`)**: Presets (`25m`, `50m`, `1h20m`) plus **Custom Duration** (set any Hours, Minutes, and Seconds — e.g. `1h 20m 00s`) and custom Subject picker, logging straight into your 7-day focus chart.
- **Automatic Focus Logging & Custom Topics**: Finishing a timer saves the session immediately, updates today's study total and streak, and supports a user-entered study topic.
- **Account-based Study History**: Daily history begins on the account's first use, with older days available through **See more**.
- **Clean Starter Workspace**: New workspaces contain no fabricated goals, tasks, tests, or study history; the timetable has one clearly marked example block.
- **Syllabus Mastery & Test Tracker**: Chapter mastery statuses, spaced repetition review queue, and mock/test score trend chart.
- **Contact & Bug Reports**: In-app support pages send feedback to the configured support address through SMTP.

## Running Locally

```powershell
pip install -r requirements.txt
python server.py
```

Open **http://127.0.0.1:8000** in your browser. The printed Network URL is only suitable for unencrypted local access; sign-in from another device requires HTTPS.

### Vercel deployment status

`server.py` exports the existing HTTP handler for Vercel's Python Functions entrypoint. This addresses Vercel's missing-entrypoint build error, but does **not** make this SQLite-based application production-ready on Vercel: function filesystems are read-only apart from temporary storage, and local SQLite databases and uploaded files are not durable or shared across function instances. Do not use a Vercel deployment for persistent accounts/planner data until storage has been migrated to managed persistent services (a hosted database and durable file storage). For the current SQLite design, deploy on a host that provides a persistent disk.

### Google sign-in setup

Set `GOOGLE_CLIENT_ID` to your Google OAuth 2.0 **Web application client ID** in the local `.env` file and in the hosted server's environment. Do not use an API key or client secret. In Google Cloud Console, add each exact app origin to that client's **Authorized JavaScript origins** (for local use, add `http://localhost:8000` and `http://127.0.0.1:8000` if you use both). Hosted deployments must use HTTPS and authorize the deployed origin as well. If Google reports that the origin is not allowed, the client ID or authorized-origin list does not match the URL you are visiting. Google sign-in from another device on the local network also requires a trusted HTTPS origin; the HTTP LAN URL is not sufficient.

For local Windows use, add `GOOGLE_CLIENT_ID=your-web-client-id.apps.googleusercontent.com` to `.env`, save it, stop the running server, then start StudyFlow again with `.\start_studyflow.ps1`. The launcher clears inherited values for this setting so the saved `.env` value is the one the app uses. The sign-in dialog reports when the setting is missing.

### Email and password sign-in

Email/password registration works without SMTP and signs users in immediately. SMTP is only needed for password-reset emails and Contact Us / Report a Bug delivery. Set these environment variables on the server (never commit credentials). `APP_BASE_URL` is needed for email links; public deployments must use the HTTPS URL users visit:

```powershell
$env:SMTP_HOST = "smtp.example.com"
$env:SMTP_PORT = "587"
$env:SMTP_USERNAME = "your-smtp-user"
$env:SMTP_PASSWORD = "your-smtp-password"
$env:SMTP_FROM_EMAIL = "studyflow@example.com"
$env:APP_BASE_URL = "https://your-public-domain.example"
$env:SUPPORT_NAME = "StudyFlow Support"
$env:CONTACT_EMAIL = "support@example.com"
$env:CONTACT_PHONE = "your-public-phone-number"
```

For local development, `APP_BASE_URL` can be `http://127.0.0.1:8000`. `CONTACT_EMAIL` routes Contact Us and Report a Bug submissions; those forms require a valid SMTP host, port, login, password, sender address, and support recipient. With Brevo, use its SMTP host, SMTP login, SMTP key, and a sender address verified in Brevo (not the API key). If using Gmail SMTP, use a Google App Password (with 2-Step Verification enabled), never your regular Gmail password. Users create a separate StudyFlow password; Google passwords are only entered on Google’s sign-in page. Passwords are stored as salted PBKDF2 hashes, and password-reset links expire after one hour. To connect Google and password sign-in to the same planner, users must prove control of both methods once; simply claiming a matching email address is not enough.

On Windows, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\start_studyflow.ps1`. The first run creates a local `.env` file from `.env.example`; open `.env` in VS Code and replace the placeholders. `.env` is ignored by Git and is not committed. Stop any already-running StudyFlow server before starting another instance.

Planner data is stored in SQLite on the server, separated by the Google or email account identity. Email credentials and sessions live in `data/auth.db`; planner data and uploaded notes live in the per-account planner database and upload folder. The first authenticated account claims the existing local planner database and its uploaded notes; later accounts receive separate storage. For a hosted deployment, keep the full `data` directory on persistent storage and back it up; ephemeral hosting disks will not preserve SQLite data across redeploys. The API does not expose planner data anonymously.

The dashboard tracks a **timetable streak** only when every scheduled block for a day is checked off, and a separate **focus streak** from days with logged focus sessions. Daily study-time history is retained in SQLite.
