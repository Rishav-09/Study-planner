import { api } from "../api.js";
import { icon } from "../icons.js";
import { esc } from "../state.js";

const SUPPORT_PAGES = {
  contact: {
    title: "Contact Us",
    description: "Questions, account help, or suggestions? Send a note to the StudyFlow team.",
  },
  bug: {
    title: "Report a Bug",
    description: "Tell us what went wrong so we can investigate and improve StudyFlow.",
  },
};

function supportNotice(config, showDirectEmail = true) {
  if (config.form_enabled) return "";
  const missingSettings = Array.isArray(config.missing_settings)
    ? config.missing_settings.filter((setting) => typeof setting === "string")
    : [];
  const missingText = missingSettings.length
    ? `Missing or invalid server settings: ${missingSettings.map(esc).join(", ")}.`
    : "The server's email settings are incomplete.";
  return `
    <div class="support-config-notice" role="status">
      The support form is unavailable. ${missingText}
      ${showDirectEmail && config.contact_email
        ? `You can email us directly at <a href="mailto:${encodeURIComponent(config.contact_email)}">${esc(config.contact_email)}</a>.`
        : ""}
    </div>
  `;
}

function contactMarkup(config) {
  return `
    <div class="support-layout">
      <section class="support-card support-intro-card">
        <div class="support-icon">${icon("mail", 21)}</div>
        <p class="support-eyebrow">${esc(config.support_name || "WE’RE HERE TO HELP")}</p>
        <h2>Let’s find a way forward.</h2>
        <p>Share what you need help with. We’ll reply to the email address you include in your message.</p>
        <div class="support-direct-contact">
          <span class="support-direct-label">EMAIL</span>
          ${config.contact_email
            ? `<a href="mailto:${encodeURIComponent(config.contact_email)}">${esc(config.contact_email)}</a>`
            : `<span class="support-muted">Contact email coming soon</span>`}
          ${config.contact_phone
            ? `<span class="support-contact-phone">Phone · ${esc(config.contact_phone)}</span>`
            : ""}
        </div>
        <p class="support-privacy-note">Please don’t include your password, sign-in codes, or private documents.</p>
      </section>

      <section class="support-card">
        <h2 class="support-form-title">Send us a message</h2>
        ${supportNotice(config, false)}
        <form class="support-form" data-support-form="contact">
          <label>Your name
            <input class="input" type="text" name="name" autocomplete="name" maxlength="100" required />
          </label>
          <label>Email address
            <input class="input" type="email" name="email" autocomplete="email" maxlength="254" required />
          </label>
          <label>What can we help with?
            <select class="select" name="topic" required>
              <option value="General question">General question</option>
              <option value="Account help">Account help</option>
              <option value="Suggestion">Suggestion</option>
              <option value="Other">Other</option>
            </select>
          </label>
          <label>Message
            <textarea class="textarea" name="message" rows="5" maxlength="5000" required placeholder="Tell us a little about what you need…"></textarea>
          </label>
          <p class="support-form-status" role="status" aria-live="polite"></p>
          <button class="btn btn-primary" type="submit" ${config.form_enabled ? "" : "disabled"}>
            ${icon("send", 15)} Send message
          </button>
        </form>
      </section>
    </div>
  `;
}

function bugMarkup(config) {
  return `
    <div class="support-layout">
      <section class="support-card support-intro-card support-bug-intro">
        <div class="support-icon">${icon("bug", 21)}</div>
        <p class="support-eyebrow">${esc(config.support_name || "STUDYFLOW SUPPORT")}</p>
        <h2>Every clear report helps.</h2>
        <p>A short description and the steps that led to the issue can help us reproduce and fix it faster.</p>
        <ul class="support-guidelines">
          <li>Describe what you expected and what happened instead.</li>
          <li>Include steps to reproduce it, if you know them.</li>
          <li>Never include passwords or private study files.</li>
        </ul>
        ${supportNotice(config)}
      </section>

      <section class="support-card">
        <h2 class="support-form-title">Bug report</h2>
        <form class="support-form" data-support-form="bug">
          <label>Short summary
            <input class="input" type="text" name="title" maxlength="160" required placeholder="What went wrong?" />
          </label>
          <label>Where did it happen?
            <select class="select" name="page">
              <option value="">Not sure</option>
              <option value="Dashboard">Dashboard</option>
              <option value="Timetable">Timetable</option>
              <option value="Goals">Goals</option>
              <option value="To-Do List">To-Do List</option>
              <option value="Notes Vault">Notes Vault</option>
              <option value="Syllabus & Revision">Syllabus &amp; Revision</option>
              <option value="Test Tracker">Test Tracker</option>
              <option value="Sign-in">Sign-in</option>
              <option value="Other">Other</option>
            </select>
          </label>
          <label>What happened?
            <textarea class="textarea" name="description" rows="4" maxlength="5000" required placeholder="What did you expect, and what happened instead?"></textarea>
          </label>
          <label>Steps to reproduce <span class="support-optional">(optional)</span>
            <textarea class="textarea" name="steps" rows="3" maxlength="5000" placeholder="1. Open…  2. Select…  3. Notice…"></textarea>
          </label>
          <div class="grid-2 support-reporter-fields">
            <label>Your name <span class="support-optional">(optional)</span>
              <input class="input" type="text" name="name" autocomplete="name" maxlength="100" />
            </label>
            <label>Email for a follow-up <span class="support-optional">(optional)</span>
              <input class="input" type="email" name="email" autocomplete="email" maxlength="254" />
            </label>
          </div>
          <p class="support-form-status" role="status" aria-live="polite"></p>
          <button class="btn btn-primary" type="submit" ${config.form_enabled ? "" : "disabled"}>
            ${icon("send", 15)} Submit bug report
          </button>
        </form>
      </section>
    </div>
  `;
}

export async function renderSupport(root, actionsEl, page) {
  const pageInfo = SUPPORT_PAGES[page];
  if (actionsEl) actionsEl.innerHTML = "";
  root.innerHTML = `<div class="support-loading card" data-support-loading="${page}">Loading support options…</div>`;

  let config;
  try {
    config = await api.getSupportConfig();
  } catch (error) {
    if (!root.isConnected || !root.querySelector(`[data-support-loading="${page}"]`)) return;
    root.innerHTML = `
      <section class="support-loading card" role="alert">
        <strong>Support options couldn’t be loaded.</strong>
        <p>${esc(error.message || "Please try again.")}</p>
      </section>
    `;
    return;
  }

  if (!root.isConnected || !root.querySelector(`[data-support-loading="${page}"]`)) return;
  root.innerHTML = `
    <section class="support-page">
      <header class="support-page-heading">
        <p class="support-eyebrow">STUDYFLOW SUPPORT</p>
        <h2>${pageInfo.title}</h2>
        <p>${pageInfo.description}</p>
      </header>
      ${page === "contact" ? contactMarkup(config) : bugMarkup(config)}
    </section>
  `;

  const form = root.querySelector("[data-support-form]");
  if (!form || !config.form_enabled) return;
  form.onsubmit = async (event) => {
    event.preventDefault();
    const formData = new FormData(form);
    const payload = Object.fromEntries(formData.entries());
    const status = form.querySelector(".support-form-status");
    const button = form.querySelector('button[type="submit"]');
    status.textContent = "";
    button.disabled = true;
    try {
      const result = await api.submitSupportMessage(page, payload);
      status.textContent = result.message;
      status.classList.remove("is-error");
      form.reset();
    } catch (error) {
      status.textContent = error.message || "We couldn’t send your message. Please try again.";
      status.classList.add("is-error");
    } finally {
      button.disabled = false;
    }
  };
}
