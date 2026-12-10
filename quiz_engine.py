"""Smart Notes-Grounded Quiz Engine (Vault notes + fallback topic bank + optional Gemini API)."""

from __future__ import annotations

import json
import os
import random
import re
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any

import db

# Curated fallback questions when user has not uploaded notes for a topic yet
TOPIC_BANK: dict[str, list[dict[str, Any]]] = {
    "reproduction": [
        {
            "difficulty": "easy",
            "prompt": "Which type of asexual reproduction is seen in Amoeba?",
            "options": ["Binary fission", "Budding", "Spore formation", "Fragmentation"],
            "answer_index": 0,
            "explanation": "Amoeba divides into two equal daughter cells by binary fission.",
        },
        {
            "difficulty": "easy",
            "prompt": "Which part of a flower produces pollen grains?",
            "options": ["Anther", "Stigma", "Ovary", "Sepal"],
            "answer_index": 0,
            "explanation": "The stamen's anther produces pollen grains (male gametophytes).",
        },
        {
            "difficulty": "medium",
            "prompt": "In humans, fertilization of the ovum normally occurs in which structure?",
            "options": ["Ampulla of fallopian tube", "Uterine cavity", "Cervix", "Ovary surface"],
            "answer_index": 0,
            "explanation": "Fertilization takes place in the ampullary region of the fallopian tube.",
        },
        {
            "difficulty": "medium",
            "prompt": "Which pair of organisms reproduce asexually by budding?",
            "options": ["Hydra and Yeast", "Amoeba and Plasmodium", "Spirogyra and Planaria", "Rhizopus and Fern"],
            "answer_index": 0,
            "explanation": "Both Hydra (multicellular) and Yeast (unicellular fungus) reproduce by budding.",
        },
        {
            "difficulty": "hard",
            "prompt": "What is the unique result of double fertilization in angiosperms?",
            "options": [
                "One diploid zygote and one triploid primary endosperm nucleus",
                "Two diploid zygotes inside a single ovule",
                "One haploid embryo and one diploid seed coat",
                "Two triploid endosperm nuclei without a zygote",
            ],
            "answer_index": 0,
            "explanation": "Syngamy forms the diploid (2n) zygote while triple fusion forms the triploid (3n) endosperm.",
        },
        {
            "difficulty": "hard",
            "prompt": "Which statement about the human placenta is INCORRECT?",
            "options": [
                "Maternal and fetal blood mix directly inside placental capillaries",
                "It facilitates transport of oxygen and nutrients to the embryo",
                "It removes carbon dioxide and excretory wastes from the fetus",
                "It acts as an endocrine tissue secreting hCG and progesterone",
            ],
            "answer_index": 0,
            "explanation": "Maternal and fetal blood remain separated by the placental barrier and do not mix directly.",
        },
    ],
    "probability": [
        {
            "difficulty": "easy",
            "prompt": "For any event E, what is the value of P(E) + P(not E)?",
            "options": ["1", "0", "0.5", "Depends on sample space"],
            "answer_index": 0,
            "explanation": "Complementary events always sum to 1.",
        },
        {
            "difficulty": "medium",
            "prompt": "If A and B are independent events with P(A) = 0.4 and P(B) = 0.5, what is P(A ∩ B)?",
            "options": ["0.20", "0.90", "0.10", "0.45"],
            "answer_index": 0,
            "explanation": "For independent events, P(A ∩ B) = P(A) × P(B) = 0.4 × 0.5 = 0.20.",
        },
        {
            "difficulty": "hard",
            "prompt": "What is the probability of getting at least one head in 3 fair coin tosses?",
            "options": ["7/8", "3/8", "1/2", "5/8"],
            "answer_index": 0,
            "explanation": "P(at least 1 head) = 1 - P(no heads) = 1 - (1/2)^3 = 1 - 1/8 = 7/8.",
        },
    ],
    "optics": [
        {
            "difficulty": "easy",
            "prompt": "What is the SI unit of power of a lens?",
            "options": ["Dioptre", "Watt", "Candela", "Lumen"],
            "answer_index": 0,
            "explanation": "Power P = 1/f (in metres) is measured in dioptres (D).",
        },
        {
            "difficulty": "medium",
            "prompt": "Which phenomenon explains why a swimming pool appears shallower than its real depth?",
            "options": ["Refraction of light", "Total internal reflection", "Diffraction", "Dispersion"],
            "answer_index": 0,
            "explanation": "Light bends away from the normal when moving from water to air due to refraction.",
        },
        {
            "difficulty": "hard",
            "prompt": "For total internal reflection to occur, which condition MUST hold?",
            "options": [
                "Light travels from denser to rarer medium with incidence angle > critical angle",
                "Light travels from rarer to denser medium with incidence angle < critical angle",
                "Angle of incidence equals exactly 0 degrees",
                "Both media must have identical refractive indices",
            ],
            "answer_index": 0,
            "explanation": "TIR requires denser → rarer medium and i > i_c.",
        },
    ],
    "polity": [
        {
            "difficulty": "easy",
            "prompt": "Which Part of the Indian Constitution deals with Fundamental Rights?",
            "options": ["Part III", "Part IV", "Part II", "Part V"],
            "answer_index": 0,
            "explanation": "Articles 12–35 in Part III enshrine Fundamental Rights.",
        },
        {
            "difficulty": "medium",
            "prompt": "Which Article empowers the Supreme Court to issue writs for Fundamental Rights?",
            "options": ["Article 32", "Article 226", "Article 14", "Article 356"],
            "answer_index": 0,
            "explanation": "Article 32 grants Supreme Court writ jurisdiction; Article 226 is for High Courts.",
        },
        {
            "difficulty": "hard",
            "prompt": "Which writ is issued to inquire into the legality of a person's claim to a public office?",
            "options": ["Quo Warranto", "Certiorari", "Mandamus", "Prohibition"],
            "answer_index": 0,
            "explanation": "Quo Warranto literally means 'by what authority' and checks unlawful public office tenure.",
        },
    ],
}


def _extract_pdf_text_lightweight(raw_bytes: bytes) -> str:
    """Best-effort pure-Python text extraction from uncompressed/zlib PDF streams."""
    chunks: list[str] = []
    # 1. Try direct literal text strings outside or inside compressed streams
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", raw_bytes, flags=re.S):
        candidate = stream
        try:
            candidate = zlib.decompress(stream)
        except Exception:
            pass
        for txt in re.findall(rb"\(([^()]{2,200})\)", candidate):
            decoded = txt.decode("latin-1", errors="ignore")
            if sum(c.isalnum() or c.isspace() for c in decoded) >= len(decoded) * 0.65:
                chunks.append(decoded)
    return " ".join(chunks)[:12000]


def search_vault_for_topic(
    topic: str,
    db_path: Path,
    uploads_dir: Path,
) -> list[dict[str, Any]]:
    """Find matching notes and readable uploaded files in the Notes Vault for a topic."""
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9]{3,}", topic)]
    if not tokens:
        tokens = [topic.strip().lower()]

    with db.get_connection(db_path) as conn:
        folders = {
            r["id"]: dict(r)
            for r in conn.execute("SELECT id, name, parent_id FROM note_folders").fetchall()
        }
        notes = db.rows_to_dicts(conn.execute("SELECT * FROM notes_items").fetchall())

    matched: list[dict[str, Any]] = []
    for n in notes:
        folder_name = folders.get(n["folder_id"], {}).get("name", "")
        hay = f"{n['title']} {n['tags']} {n['file_name']} {folder_name} {n['content'][:500]}".lower()
        score = sum(2 if tok in n["title"].lower() or tok in folder_name.lower() else 1 for tok in tokens if tok in hay)
        if score == 0:
            continue

        extracted_text = n["content"] or ""
        if n["item_type"] == "file" and n["stored_name"]:
            fpath = uploads_dir / n["stored_name"]
            if fpath.is_file():
                ext = fpath.suffix.lower()
                if ext in (".txt", ".md", ".csv", ".json"):
                    extracted_text = fpath.read_text(encoding="utf-8", errors="ignore")[:12000]
                elif ext == ".pdf":
                    extracted_text = _extract_pdf_text_lightweight(fpath.read_bytes())

        matched.append(
            {
                "id": n["id"],
                "title": n["title"],
                "folder_name": folder_name,
                "item_type": n["item_type"],
                "file_name": n["file_name"],
                "text": extracted_text,
                "score": score,
            }
        )

    matched.sort(key=lambda x: x["score"], reverse=True)
    return matched


def _parse_facts_from_notes(matched_notes: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Extract (term, fact) pairs from markdown/text Vault notes."""
    facts: list[dict[str, str]] = []
    for note in matched_notes:
        text = note.get("text", "")
        for raw_line in text.splitlines():
            line = raw_line.strip().lstrip("-*• ").strip()
            if not line or line.startswith("#"):
                continue
            # Match **Term**: definition  OR  Term: definition  OR  Term — definition
            m = re.match(r"^\*\*(.+?)\*\*\s*[:—-]\s*(.+)$", line)
            if not m:
                m = re.match(r"^([A-Za-z0-9 /()]{3,45}?)\s*[:—]\s*(.{12,})$", line)
            if m:
                term = re.sub(r"[*_`]", "", m.group(1)).strip()
                desc = re.sub(r"[*_`]", "", m.group(2)).strip()
                if len(term) >= 2 and len(desc) >= 8:
                    facts.append({"term": term, "desc": desc, "source": note["title"]})
    return facts


def _build_questions_from_facts(
    facts: list[dict[str, str]],
    topic: str,
    intensity: str,
    count: int,
) -> list[dict[str, Any]]:
    """Construct Easy/Medium/Hard MCQs + recall prompts from parsed Vault facts."""
    rng = random.Random()
    questions: list[dict[str, Any]] = []
    all_terms = [f["term"] for f in facts]
    pool = facts[:]
    rng.shuffle(pool)

    for idx, fact in enumerate(pool[:count]):
        term = fact["term"]
        desc = fact["desc"]
        other_terms = [t for t in all_terms if t.lower() != term.lower()]
        while len(other_terms) < 3:
            other_terms.append(f"{topic.title()} Concept {len(other_terms) + 1}")
        distractors = rng.sample(other_terms, 3)

        if intensity == "easy":
            prompt = f'From your note "{fact["source"]}": Which term matches — "{desc}"?'
            options = [term] + distractors
            rng.shuffle(options)
            questions.append(
                {
                    "id": idx + 1,
                    "type": "mcq",
                    "difficulty": "easy",
                    "prompt": prompt,
                    "options": options,
                    "answer_index": options.index(term),
                    "explanation": f"{term}: {desc}",
                }
            )
        elif intensity == "medium":
            # Mask the term inside the explanation or ask definition-matching
            short_desc = desc[:130] + ("..." if len(desc) > 130 else "")
            prompt = f'Which concept in "{fact["source"]}" is accurately described as: "{short_desc}"?'
            options = [term] + distractors
            rng.shuffle(options)
            questions.append(
                {
                    "id": idx + 1,
                    "type": "mcq",
                    "difficulty": "medium",
                    "prompt": prompt,
                    "options": options,
                    "answer_index": options.index(term),
                    "explanation": f"Your notes define {term} as: {desc}",
                }
            )
        else:  # hard
            other_facts = [f for f in facts if f["term"] != term]
            if other_facts and idx % 2 == 0:
                wrong_partner = rng.choice(other_facts)
                false_stmt = f"{term} is primarily defined as: {wrong_partner['desc']}"
                true_stmts = [f"{f['term']}: {f['desc']}" for f in rng.sample(facts, min(3, len(facts)))]
                while len(true_stmts) < 3:
                    true_stmts.append(f"{term} plays a key role in {topic}.")
                options = [false_stmt] + true_stmts[:3]
                rng.shuffle(options)
                questions.append(
                    {
                        "id": idx + 1,
                        "type": "mcq",
                        "difficulty": "hard",
                        "prompt": f'Hard Check — Based on your notes on {topic}, which statement is INCORRECT?',
                        "options": options,
                        "answer_index": options.index(false_stmt),
                        "explanation": f"Incorrect because {term} actually means: {desc}",
                    }
                )
            else:
                keywords = [w for w in re.findall(r"[A-Za-z]{4,}", desc) if w.lower() not in ("with", "from", "that", "this", "which", "into")][:4]
                questions.append(
                    {
                        "id": idx + 1,
                        "type": "recall",
                        "difficulty": "hard",
                        "prompt": f'Active Recall (Hard): Without looking at "{fact["source"]}", explain "{term}" and include key details/examples.',
                        "expected_keywords": keywords,
                        "sample_answer": f"{term}: {desc}",
                        "explanation": f"From your notes: {term} — {desc}",
                    }
                )
    return questions


def _try_gemini_quiz(
    api_key: str,
    topic: str,
    intensity: str,
    count: int,
    matched_notes: list[dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """Optional Gemini API call when user provides a GEMINI_API_KEY."""
    notes_context = "\n\n".join(
        f"Note '{n['title']}' (Folder: {n['folder_name']}):\n{n['text'][:3000]}"
        for n in matched_notes[:3]
        if n.get("text")
    )
    grounding = (
        f"Base the questions strictly on these student notes:\n{notes_context}"
        if notes_context
        else f"The student has not uploaded notes for '{topic}'. Generate original syllabus questions on '{topic}'."
    )
    prompt = (
        f"Generate {count} {intensity.upper()}-difficulty study quiz questions on '{topic}'.\n"
        f"{grounding}\n"
        "Return ONLY valid JSON: an array of objects, each with keys: "
        '"type" ("mcq"), "difficulty", "prompt", "options" (4 strings), "answer_index" (0-3), "explanation".'
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        cleaned = re.sub(r"^```json\s*|\s*```$", "", text.strip(), flags=re.I)
        parsed = json.loads(cleaned)
        if isinstance(parsed, list) and parsed:
            for i, q in enumerate(parsed):
                q["id"] = i + 1
                q.setdefault("type", "mcq")
                q.setdefault("difficulty", intensity)
            return parsed
    except Exception:
        return None
    return None


def generate_quiz(
    topic: str,
    intensity: str,
    count: int,
    db_path: Path,
    uploads_dir: Path,
) -> dict[str, Any]:
    """Generate a quiz grounded in Notes Vault if available, else topic knowledge."""
    clean_topic = topic.strip() or "General Study"
    if intensity not in ("easy", "medium", "hard"):
        intensity = "medium"
    count = max(1, min(10, count))

    matched_notes = search_vault_for_topic(clean_topic, db_path, uploads_dir)

    with db.get_connection(db_path) as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = 'gemini_api_key'").fetchone()
        api_key = (row["value"] if row else "") or os.environ.get("GEMINI_API_KEY", "")

    if api_key.strip():
        ai_qs = _try_gemini_quiz(api_key.strip(), clean_topic, intensity, count, matched_notes)
        if ai_qs:
            return {
                "topic": clean_topic,
                "intensity": intensity,
                "engine": "gemini",
                "source_mode": "vault_notes" if matched_notes else "topic_ai",
                "matched_notes": [
                    {"id": n["id"], "title": n["title"], "folder_name": n["folder_name"]}
                    for n in matched_notes
                ],
                "questions": ai_qs,
            }

    # Built-in Smart Quiz Engine (Zero-Key)
    facts = _parse_facts_from_notes(matched_notes)
    questions: list[dict[str, Any]] = []
    source_mode = "topic_general"

    if facts:
        source_mode = "vault_notes"
        questions = _build_questions_from_facts(facts, clean_topic, intensity, count)

    # Supplement from built-in curated topic bank if needed
    topic_lower = clean_topic.lower()
    bank_hits: list[dict[str, Any]] = []
    for key, qlist in TOPIC_BANK.items():
        if key in topic_lower or topic_lower in key:
            bank_hits.extend(qlist)

    if len(questions) < count and bank_hits:
        if source_mode == "topic_general":
            source_mode = "topic_bank"
        preferred = [q for q in bank_hits if q["difficulty"] == intensity]
        others = [q for q in bank_hits if q["difficulty"] != intensity]
        for q in (preferred + others):
            if len(questions) >= count:
                break
            if any(existing["prompt"] == q["prompt"] for existing in questions):
                continue
            item = dict(q)
            item["id"] = len(questions) + 1
            item["type"] = "mcq"
            questions.append(item)

    # If still fewer than requested (or generic custom topic with no uploaded files yet),
    # create structured active-recall prompts tailored to intensity!
    if len(questions) < count:
        if matched_notes and not facts:
            source_mode = "vault_file_prompt"
        recall_templates = {
            "easy": [
                (f"Core Definition ({clean_topic}): Define '{clean_topic}' in 2-3 clear sentences and give 1 concrete example.", "Include the core definition and at least one real example."),
                (f"Key Terminology ({clean_topic}): List 3 essential terms or formulas you need to remember for {clean_topic}.", "Name 3 key terms/formulas and what each represents."),
                (f"Quick Check ({clean_topic}): Why is {clean_topic} important in your syllabus, and where is it applied?", "State its primary purpose and one application."),
            ],
            "medium": [
                (f"Mechanism / Process ({clean_topic}): Explain step-by-step how {clean_topic} works or how problems on it are solved.", "Walk through the steps in order without skipping transitions."),
                (f"Common Pitfall ({clean_topic}): What is a common mistake students make in {clean_topic}, and how do you avoid it?", "Identify one trap/exception and the rule that prevents it."),
                (f"Application ({clean_topic}): Create or describe a medium-level test problem on {clean_topic} and outline its solution.", "State the problem setup, formula/rule used, and final approach."),
            ],
            "hard": [
                (f"Deep Synthesis ({clean_topic}): Compare two closely related concepts or cases inside {clean_topic} and state when each applies.", "Contrast conditions, differences, and edge cases clearly."),
                (f"Edge Case / Exception ({clean_topic}): Under what boundary conditions does a standard rule in {clean_topic} break or change?", "Explain the exception and why the rule changes."),
                (f"Feynman Challenge ({clean_topic}): Teach {clean_topic} from scratch without jargon, then summarize the hardest exam trap.", "Explain simply first, then give the high-difficulty exam twist."),
            ],
        }
        for idx, (prompt_txt, sample_ans) in enumerate(recall_templates[intensity]):
            if len(questions) >= count:
                break
            questions.append(
                {
                    "id": len(questions) + 1,
                    "type": "recall",
                    "difficulty": intensity,
                    "prompt": prompt_txt,
                    "expected_keywords": [w for w in re.findall(r"[A-Za-z]{4,}", clean_topic)],
                    "sample_answer": sample_ans,
                    "explanation": sample_ans,
                }
            )

    return {
        "topic": clean_topic,
        "intensity": intensity,
        "engine": "smart_local",
        "source_mode": source_mode,
        "matched_notes": [
            {"id": n["id"], "title": n["title"], "folder_name": n["folder_name"]}
            for n in matched_notes
        ],
        "questions": questions,
    }
