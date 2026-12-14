# StudyFlow — Interactive Study Planner

A customizable, full-stack study planner built with Python (stdlib HTTP server + SQLite) and a Gen-Z tactile animated web UI — adaptable to **any exam, degree, coding prep, or personal learning goal**.

See [GUIDE.md](GUIDE.md) for a complete feature walkthrough (also available inside the app via the **Guide** button and inside **Notes Vault → Start Here — Guide**).

## Key Features

- **Secure Account Access**: Email/StudyFlow-password sign-up, Google sign-in for linked accounts, expiring password-reset links, and safe account linking to share one planner across both sign-in methods.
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

### Vercel deployment with Supabase

Vercel Functions cannot persist SQLite files: their filesystem is read-only except for temporary `/tmp` storage, which is not durable or shared between function instances. When `DATABASE_URL` is set, StudyFlow uses Supabase Postgres for auth and per-account planner data, and a private Supabase Storage bucket for note uploads. Without `DATABASE_URL`, local development and persistent-disk hosts continue to use SQLite.

1. Create a Supabase project and a **private** Storage bucket named `studyflow-notes`.
2. In Supabase, open **Connect** and copy the **Transaction pooler** connection string. Set it as `DATABASE_URL`; keep the password encoded exactly as Supabase provides it.
3. In Vercel **Project Settings → Environment Variables**, set `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_STORAGE_BUCKET=studyflow-notes`, `GOOGLE_CLIENT_ID`, and `APP_BASE_URL`.
4. Keep `SUPABASE_SERVICE_ROLE_KEY` server-side only. Never put it in frontend JavaScript or commit it to GitHub. SMTP variables are optional unless you need password-reset and support emails.
5. Redeploy the Vercel project. The app creates its database schemas/tables on first use. Add the deployed HTTPS origin to the Google OAuth client's **Authorized JavaScript origins**.

Supabase's free plan has usage limits and can pause projects after inactivity; check its current [pricing and limits](https://supabase.com/pricing). A newly configured Supabase project does not automatically receive planner data from a local SQLite database. The old Vercel SQLite files were not persistent, so users may need to set up their planner again.

### Alternative: deploy with a persistent disk on Render

The repository includes `render.yaml`, which creates a Python web service and mounts a persistent disk at `/var/data`. Planner SQLite files, auth accounts, and note uploads use that disk through `STUDYFLOW_DATA_DIR`. Render's persistent disks require a paid web-service plan and attach to one service instance. Use the Vercel/Supabase setup above if you need to keep the current Vercel host without paying for a Render disk.

1. In Render, choose **New → Blueprint**, connect this repository, and deploy the `render.yaml` blueprint.
2. In the new service's **Environment** settings, set `GOOGLE_CLIENT_ID` to your OAuth Web client ID and `APP_BASE_URL` to the exact HTTPS URL Render assigned to the service (for example, `https://studyflow-planner.onrender.com`).
3. If you want password-reset emails and Contact Us / Report a Bug delivery, set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and `CONTACT_EMAIL`. Use a Brevo SMTP key, not its API key. `SUPPORT_NAME` and `CONTACT_PHONE` are optional.
4. In Google Cloud Console, add the Render HTTPS origin (scheme and hostname only, no trailing slash) to the same OAuth client's **Authorized JavaScript origins**.
5. Redeploy after setting the environment values. Back up the Render disk regularly; local databases on your computer are not automatically copied to the new service.

If Google says the app is in testing, add each allowed Google account under **Google Auth Platform → Audience → Test users**. To allow general users, publish the OAuth app and complete Google's verification requirements if prompted; the application cannot bypass Google's access restrictions.

### Google sign-in setup

Set `GOOGLE_CLIENT_ID` to your Google OAuth 2.0 **Web application client ID** in the local `.env` file and in the hosted server's environment. On Render, set it in the service's **Environment** settings; on Vercel, set it under **Project Settings → Environment Variables** (`.env` is not deployed). Do not use an API key or client secret. In Google Cloud Console, add each exact app origin to that client's **Authorized JavaScript origins** (for local use, add `http://localhost:8000` and `http://127.0.0.1:8000` if you use both). Hosted deployments must use HTTPS and authorize the deployed origin as well. If Google reports that the origin is not allowed, the client ID or authorized-origin list does not match the URL you are visiting. Google sign-in from another device on the local network also requires a trusted HTTPS origin; the HTTP LAN URL is not sufficient.

Create new accounts with an email address and a StudyFlow password. Google appears on the **Log in** screen, not normal sign-up. The first time an existing password account uses Google, confirm its StudyFlow password once to link the verified Google identity; later Google sign-ins open that same planner. Google sign-in does not create a new account. Existing Google-linked accounts remain usable.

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

With SQLite mode, email credentials and sessions live in `data/auth.db`, and each account's planner database and uploads are stored separately. In Vercel/Supabase mode, each account gets a separate Postgres schema and uploads are stored under that account's private-bucket prefix. Local SQLite planner data is not automatically copied to Supabase. The API does not expose planner data anonymously.

The dashboard tracks a **timetable streak** only when every scheduled block for a day is checked off, and a separate **focus streak** from days with logged focus sessions. Daily study-time history is retained in SQLite.
