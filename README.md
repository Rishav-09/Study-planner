# StudyFlow — Interactive Study Planner

A customizable, full-stack study planner built with Python (stdlib HTTP server + SQLite) and a Gen-Z tactile animated web UI — adaptable to **any exam, degree, coding prep, or personal learning goal**.

See [GUIDE.md](GUIDE.md) for a complete feature walkthrough (also available inside the app via the **Guide** button and inside **Notes Vault → Start Here — Guide**).

## Key Features

- **Custom Branding & Starter Templates**: Rename your workspace & target goal anytime, or switch between *General Study*, *Competitive Exams*, *Tech & Placement Prep*, and *Blank Custom Slate* templates.
- **Colourful Timetable Grid**: Edit mode with a custom **Time Slot Picker** (no native browser popups), subject colours, and vibrant View mode with today's column highlighted.
- **3-Tier Goals Tracker**: Daily, Weekly, and Monthly goals with checkboxes, progress bars, and subject tags.
- **Priority To-Do List**: High/Medium/Low priority tasks with due dates and quick completion.
- **Folder-Based Notes Vault**: Nested folders, Markdown note editor, drag-and-drop file upload (PDFs, handwritten note photos, docs), in-app preview, search, and downloads.
- **Custom Focus Timer (`HH:MM:SS`)**: Presets (`25m`, `50m`, `1h20m`) plus **Custom Duration** (set any Hours, Minutes, and Seconds — e.g. `1h 20m 00s`) and custom Subject picker, logging straight into your 7-day focus chart.
- **Syllabus Mastery & Test Tracker**: Chapter mastery statuses, spaced repetition review queue, and mock/test score trend chart.

## Running Locally

```powershell
python server.py
```

Open **http://127.0.0.1:8000** in your browser (or use the **Network** URL printed in the terminal / Settings to open on your phone over the same Wi-Fi).
