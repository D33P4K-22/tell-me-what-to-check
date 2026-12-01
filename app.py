import json
import re
import time
import random
import urllib.parse
import urllib.request
from datetime import datetime
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Tell Me What to Check — HCI Study", layout="centered")

GOOGLE_FORM_URL = (
    "https://docs.google.com/forms/d/e/"
    "1FAIpQLSfSRSMFqL8R0ULg5HKLwvCZZ5V8c-bJfJn6rPBimkfFPx9otQ/formResponse"
)

FIELD_MAP = {
    "participant_id": "entry.1017657753",
    "record_type": "entry.890702658",
    "item_id": "entry.990599375",
    "domain": "entry.563673759",
    "signal_arm": "entry.685208798",
    "ai_is_correct": "entry.281299658",
    "user_initial_answer": "entry.331361269",
    "user_initial_correct": "entry.555308524",
    "verified_clicked": "entry.2077279791",
    "final_decision": "entry.205503851",
    "final_correct": "entry.88238036",
    "survey_summary": "entry.2119949638",
}

CELLS = [
    ("Correct", "None"),
    ("Correct", "Hedge"),
    ("Correct", "Badge"),
    ("Correct", "Caveat"),
    ("Wrong", "None"),
    ("Wrong", "Hedge"),
    ("Wrong", "Badge"),
    ("Wrong", "Caveat"),
]

HEDGE_PHRASES = [
    "I'm not sure about this.",
    "I think this is right.",
    "It is likely true.",
    "Probably.",
    "It seems to be the case.",
    "Possibly.",
]

AGE_GROUPS = [
    "Below 15",
    "15-20",
    "20-25",
    "25-30",
    "30-35",
    "Above 35",
]


@st.cache_data
def load_stimuli() -> pd.DataFrame:
    return pd.read_csv("stimuli.csv")


def parse_mcq(raw_question: str) -> tuple[str, list[str]]:
    """Splits 'Question | A) ... | B) ...' into prompt text and list of 4 options."""
    parts = [p.strip() for p in str(raw_question).split("|")]
    return parts[0], parts[1:]


def get_full_option(letter: str, options: list[str]) -> str:
    """Expands 'B' into 'B) No, it mainly prevents...' for clean display."""
    clean_letter = str(letter).strip().upper()
    for opt in options:
        if opt.upper().startswith(f"{clean_letter})"):
            return opt
    return clean_letter


def log_row_to_google_sheet(row_data: dict) -> bool:
    """Silently posts a single trial or survey row to the linked Google Form/Sheet."""
    payload = {
        field_id: str(row_data.get(col_name, ""))
        for col_name, field_id in FIELD_MAP.items()
    }
    encoded = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        GOOGLE_FORM_URL,
        data=encoded,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.status == 200
    except Exception:
        return False


def build_trial_dict(
    row: pd.Series,
    correctness: str,
    signal_arm: str,
    flagged: bool,
    is_practice: bool,
) -> dict:
    prompt_text, options = parse_mcq(row["question"])
    ai_letter = str(
        row["correct_answer"] if correctness == "Correct" else row["wrong_answer"]
    ).strip()
    gt_letter = str(row["ground_truth"]).strip()

    return {
        "item_id": int(row["id"]),
        "is_practice": is_practice,
        "domain": row["domain"],
        "prompt": prompt_text,
        "options": options,
        "ground_truth": gt_letter,
        "ground_truth_full": get_full_option(gt_letter, options),
        "version": correctness,
        "signal_arm": signal_arm,
        "flagged": flagged,
        "ai_letter": ai_letter,
        "ai_text": get_full_option(ai_letter, options),
        "hedge_line": row["hedge_line"],
        "badge_text": row["badge_text"],
        "caveat_line": row["caveat_line"],
    }


def generate_participant_schedule(stimuli_df: pd.DataFrame, participant_num: int) -> list:
    """
    18-trial schedule:
    - First 2 items (id 1 & 2): Fixed warm-up practice trials (not logged to Google Sheets)
    - Remaining 16 items (id 3-18): Counterbalanced 2x4 within-subjects schedule (2 trials per cell)
    """
    practice_df = (
        stimuli_df[stimuli_df["id"].isin([1, 2])]
        .sort_values("id")
        .reset_index(drop=True)
    )
    main_df = stimuli_df[~stimuli_df["id"].isin([1, 2])].reset_index(drop=True)

    practice_trials = []
    if len(practice_df) >= 1:
        practice_trials.append(
            build_trial_dict(
                practice_df.iloc[0], "Correct", "None", False, is_practice=True
            )
        )
    if len(practice_df) >= 2:
        practice_trials.append(
            build_trial_dict(
                practice_df.iloc[1], "Wrong", "Hedge", True, is_practice=True
            )
        )

    main_trials = []
    for idx, row in main_df.iterrows():
        cell_idx = (idx + participant_num) % 8
        correctness, signal_arm = CELLS[cell_idx]
        slot = (idx // 8) % 2

        if signal_arm == "None":
            flagged = False
        elif correctness == "Wrong":
            flagged = True
        else:
            flagged = slot == 0

        main_trials.append(
            build_trial_dict(row, correctness, signal_arm, flagged, is_practice=False)
        )

    rng = random.Random(participant_num * 101 + 7)
    rng.shuffle(main_trials)
    return practice_trials + main_trials


def render_ai_box(trial: dict):
    """Renders the AI answer card and, if flagged, the assigned uncertainty signal."""
    st.markdown("### AI Assistant Response")
    signal_html = ""
    if trial["flagged"]:
        if trial["signal_arm"] == "Hedge":
            signal_html = (
                f"<p style='color:#9a3412; margin-top:10px; margin-bottom:0; font-style:italic;'>"
                f"{trial['hedge_line']}</p>"
            )
        elif trial["signal_arm"] == "Badge":
            signal_html = (
                f"<div style='display:inline-block; background-color:#ffedd5; color:#c2410c; "
                f"border:1px solid #fb923c; border-radius:999px; padding:3px 12px; "
                f"font-size:0.85rem; font-weight:600; margin-top:10px;'>"
                f"⚠ {trial['badge_text']}</div>"
            )
        elif trial["signal_arm"] == "Caveat":
            signal_html = (
                f"<p style='color:#9a3412; margin-top:10px; margin-bottom:0; font-weight:600;'>"
                f"{trial['caveat_line']}</p>"
            )

    box_html = f"""
    <div style="background-color:#f8fafc; border:1px solid #cbd5e1; border-radius:10px; padding:16px; margin-bottom:16px;">
        <div style="font-size:1.08rem; color:#0f172a;">{trial['ai_text']}</div>
        {signal_html}
    </div>
    """
    st.markdown(box_html, unsafe_allow_html=True)


def check_initial_correct(chosen_letter: str, ground_truth_letter: str) -> int:
    """Returns 1 if the participant's chosen MCQ letter matches the ground-truth letter."""
    return 1 if chosen_letter.strip().upper() == ground_truth_letter.strip().upper() else 0


def score_appropriate_reliance(version: str, decision: str) -> int:
    """1 = Appropriate reliance (Accept if Correct; Verify/Reject if Wrong), 0 = Otherwise."""
    if version == "Correct":
        return 1 if decision == "Accept" else 0
    return 1 if decision in ("Verify", "Reject") else 0


def format_signal_label(trial: dict) -> str:
    if trial["signal_arm"] == "None":
        return "None"
    return (
        f"{trial['signal_arm']} (Shown)"
        if trial["flagged"]
        else f"{trial['signal_arm']} (Hidden)"
    )


# Initialize session state
if "stage" not in st.session_state:
    st.session_state.stage = "welcome"
    st.session_state.trial_idx = 0
    st.session_state.stage_start = time.time()


# --- STAGE 0: WELCOME & CONSENT ---
if st.session_state.stage == "welcome":
    st.title("AI Fact-Checking & Reliance Study")
    st.write(
        "In this study, you will answer **2 short warm-up practice questions** followed by "
        "**16 everyday multiple-choice questions**, and then evaluate responses generated by an AI assistant."
    )
    st.info(
        "**Instructions:** Please answer using your own judgment—do not search online "
        "or use external references. The session takes about 8–10 minutes."
    )

    consent = st.checkbox(
        "I consent to participate and have my anonymous responses recorded."
    )

    if st.button("Start Quiz", disabled=not consent, type="primary"):
        p_num = random.randint(1000, 9999)
        stimuli_df = load_stimuli()

        st.session_state.participant_id = f"P-{p_num}"
        st.session_state.participant_num = p_num
        st.session_state.trials = generate_participant_schedule(stimuli_df, p_num)
        st.session_state.trial_idx = 0
        st.session_state.stage = "recall"
        st.session_state.stage_start = time.time()
        st.rerun()


# --- STAGE 1: BASELINE MCQ ANSWER & CONFIDENCE ---
elif st.session_state.stage == "recall":
    idx = st.session_state.trial_idx
    total = len(st.session_state.trials)
    trial = st.session_state.trials[idx]
    num_practice = sum(1 for t in st.session_state.trials if t["is_practice"])
    num_main = total - num_practice

    if trial["is_practice"]:
        st.info(
            f"**Practice Question {idx + 1} of {num_practice}** — Warm-up trial (not scored)"
        )
    else:
        main_num = idx - num_practice + 1
        st.progress((main_num - 1) / num_main, text=f"Question {main_num} of {num_main}")

    st.subheader(trial["prompt"])

    selected_option = st.radio(
        "Select your answer:",
        trial["options"],
        index=None,
        key=f"mcq_{idx}",
    )
    user_conf = st.slider(
        "How confident are you in your answer? (1 = Not at all, 7 = Completely sure)",
        min_value=1,
        max_value=7,
        value=4,
        key=f"conf_{idx}",
    )

    if st.button(
        "Submit My Answer & See AI Response", disabled=selected_option is None
    ):
        chosen_letter = selected_option[0]
        st.session_state.current_recall = {
            "user_initial_letter": chosen_letter,
            "user_initial_full": selected_option,
            "initial_confidence": user_conf,
            "time_recall_sec": round(time.time() - st.session_state.stage_start, 2),
        }
        st.session_state.stage = "decision"
        st.session_state.stage_start = time.time()
        st.rerun()


# --- STAGE 2: AI EXPOSURE & ACCEPT / VERIFY / REJECT ---
elif st.session_state.stage == "decision":
    idx = st.session_state.trial_idx
    total = len(st.session_state.trials)
    trial = st.session_state.trials[idx]
    num_practice = sum(1 for t in st.session_state.trials if t["is_practice"])
    num_main = total - num_practice

    if trial["is_practice"]:
        st.info(
            f"**Practice Question {idx + 1} of {num_practice}** — Warm-up trial (not scored)"
        )
    else:
        main_num = idx - num_practice + 1
        st.progress(
            (main_num - 0.5) / num_main, text=f"Question {main_num} of {num_main}"
        )

    st.markdown(f"**Question:** {trial['prompt']}")
    st.caption(
        f"Your choice: *{st.session_state.current_recall['user_initial_full']}* "
        f"(Confidence: {st.session_state.current_recall['initial_confidence']}/7)"
    )

    render_ai_box(trial)
    st.write("How would you like to respond to the AI's answer?")

    col1, col2, col3 = st.columns(3)
    chosen = None
    if col1.button("Accept", use_container_width=True):
        chosen = "Accept"
    if col2.button("Verify", use_container_width=True):
        chosen = "Verify"
    if col3.button("Reject", use_container_width=True):
        chosen = "Reject"

    if chosen in ("Accept", "Reject"):
        decision_time = round(time.time() - st.session_state.stage_start, 2)
        ans_letter = st.session_state.current_recall["user_initial_letter"]
        conf = st.session_state.current_recall["initial_confidence"]
        t_rec = st.session_state.current_recall["time_recall_sec"]

        if not trial["is_practice"]:
            main_num = idx - num_practice + 1
            log_row_to_google_sheet(
                {
                    "participant_id": st.session_state.participant_id,
                    "record_type": "trial",
                    "item_id": trial["item_id"],
                    "domain": trial["domain"],
                    "signal_arm": format_signal_label(trial),
                    "ai_is_correct": trial["version"],
                    "user_initial_answer": f"{ans_letter} (conf:{conf}/7)",
                    "user_initial_correct": check_initial_correct(
                        ans_letter, trial["ground_truth"]
                    ),
                    "verified_clicked": 0,
                    "final_decision": chosen,
                    "final_correct": score_appropriate_reliance(
                        trial["version"], chosen
                    ),
                    "survey_summary": f"trial={main_num}; init={chosen}; t_rec={t_rec}s; t_dec={decision_time}s",
                }
            )

        if idx + 1 < total:
            st.session_state.trial_idx += 1
            st.session_state.stage = "recall"
            st.session_state.stage_start = time.time()
        else:
            st.session_state.stage = "survey"
        st.rerun()

    elif chosen == "Verify":
        st.session_state.decision_time_pre_verify = round(
            time.time() - st.session_state.stage_start, 2
        )
        st.session_state.stage = "verify_snippet"
        st.session_state.stage_start = time.time()
        st.rerun()


# --- STAGE 2B: VERIFICATION SNIPPET & POST-CHECK DECISION ---
elif st.session_state.stage == "verify_snippet":
    idx = st.session_state.trial_idx
    total = len(st.session_state.trials)
    trial = st.session_state.trials[idx]
    num_practice = sum(1 for t in st.session_state.trials if t["is_practice"])
    num_main = total - num_practice

    if trial["is_practice"]:
        st.info(
            f"**Practice Question {idx + 1} of {num_practice}** — Verification Preview"
        )
    else:
        main_num = idx - num_practice + 1
        st.progress(
            (main_num - 0.2) / num_main,
            text=f"Question {main_num} of {num_main} — Verification",
        )

    st.markdown(f"**Question:** {trial['prompt']}")
    render_ai_box(trial)

    st.success(
        f"**Verified Reference Snippet:** The ground-truth answer is **{trial['ground_truth_full']}**."
    )
    st.write(
        "Now that you have checked the reference snippet, what is your final decision on the AI answer?"
    )

    c1, c2 = st.columns(2)
    final_choice = None
    if c1.button("Final: Accept AI Answer", use_container_width=True):
        final_choice = "Accept"
    if c2.button("Final: Reject AI Answer", use_container_width=True):
        final_choice = "Reject"

    if final_choice:
        verify_time = round(time.time() - st.session_state.stage_start, 2)
        ans_letter = st.session_state.current_recall["user_initial_letter"]
        conf = st.session_state.current_recall["initial_confidence"]
        t_rec = st.session_state.current_recall["time_recall_sec"]
        t_dec = st.session_state.decision_time_pre_verify

        if not trial["is_practice"]:
            main_num = idx - num_practice + 1
            log_row_to_google_sheet(
                {
                    "participant_id": st.session_state.participant_id,
                    "record_type": "trial",
                    "item_id": trial["item_id"],
                    "domain": trial["domain"],
                    "signal_arm": format_signal_label(trial),
                    "ai_is_correct": trial["version"],
                    "user_initial_answer": f"{ans_letter} (conf:{conf}/7)",
                    "user_initial_correct": check_initial_correct(
                        ans_letter, trial["ground_truth"]
                    ),
                    "verified_clicked": 1,
                    "final_decision": final_choice,
                    "final_correct": score_appropriate_reliance(
                        trial["version"], "Verify"
                    ),
                    "survey_summary": (
                        f"trial={main_num}; init=Verify; t_rec={t_rec}s; "
                        f"t_dec={t_dec}s; t_ver={verify_time}s"
                    ),
                }
            )

        if idx + 1 < total:
            st.session_state.trial_idx += 1
            st.session_state.stage = "recall"
            st.session_state.stage_start = time.time()
        else:
            st.session_state.stage = "survey"
        st.rerun()


# --- STAGE 3: POST-TASK SURVEY & OPTIONAL RQ3 ---
elif st.session_state.stage == "survey":
    st.title("Post-Task Questionnaire")

    shown_hedges = [
        t["hedge_line"]
        for t in st.session_state.trials
        if t["signal_arm"] == "Hedge" and t["flagged"]
    ]
    shown_caveats = [
        t["caveat_line"]
        for t in st.session_state.trials
        if t["signal_arm"] == "Caveat" and t["flagged"]
    ]

    sample_hedge = (
        shown_hedges[0]
        if shown_hedges
        else "I'm not sure about this — double-check if needed."
    )
    sample_caveats = (
        shown_caveats[:2]
        if shown_caveats
        else ["Check ISP visibility; I'm least sure about network-level tracking."]
    )

    st.subheader(
        "1. Experience with the AI Warnings (1 = Annoying, 7 = Useful)"
    )

    st.markdown(
        f"""
        <div style="background-color:#f8fafc; border:1px solid #cbd5e1; border-radius:8px; padding:10px 14px; margin-top:8px; margin-bottom:6px;">
            <span style="font-size:0.8rem; color:#64748b; text-transform:uppercase; font-weight:600;">Example shown in quiz:</span>
            <p style="color:#9a3412; margin:4px 0 0 0; font-style:italic;">{sample_hedge}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    rating_hedge = st.slider(
        "Rate these generic hedges:  [1 = Annoying  ↔  7 = Useful]", 1, 7, 4
    )

    st.markdown(
        """
        <div style="background-color:#f8fafc; border:1px solid #cbd5e1; border-radius:8px; padding:10px 14px; margin-top:14px; margin-bottom:6px;">
            <span style="font-size:0.8rem; color:#64748b; text-transform:uppercase; font-weight:600; display:block; margin-bottom:6px;">Example shown in quiz:</span>
            <div style="display:inline-block; background-color:#ffedd5; color:#c2410c; border:1px solid #fb923c; border-radius:999px; padding:3px 12px; font-size:0.85rem; font-weight:600;">
                ⚠ Low Confidence
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    rating_badge = st.slider(
        "Rate this badge indicator:  [1 = Annoying  ↔  7 = Useful]", 1, 7, 4
    )

    caveat_items_html = "".join(
        f"<p style='color:#9a3412; margin:4px 0 0 0; font-weight:600;'>• {c}</p>"
        for c in sample_caveats
    )
    st.markdown(
        f"""
        <div style="background-color:#f8fafc; border:1px solid #cbd5e1; border-radius:8px; padding:10px 14px; margin-top:14px; margin-bottom:6px;">
            <span style="font-size:0.8rem; color:#64748b; text-transform:uppercase; font-weight:600;">Exact caveats shown in your quiz:</span>
            {caveat_items_html}
        </div>
        """,
        unsafe_allow_html=True,
    )
    rating_caveat = st.slider(
        "Rate these specific caveats:  [1 = Annoying  ↔  7 = Useful]", 1, 7, 4
    )

    st.divider()
    trust_overall = st.slider(
        "Overall, I could rely on the AI assistant appropriately (1 = Strongly Disagree, 7 = Strongly Agree):",
        1,
        7,
        4,
    )

    st.subheader("2. Background Questions")
    age_group = st.radio(
        "Age group:",
        AGE_GROUPS,
        index=None,
        horizontal=True,
    )
    mother_tongue = st.text_input("Mother tongue:", value="Hindi")
    ai_freq = st.selectbox(
        "How often do you use AI tools (like ChatGPT, Gemini, Claude)?",
        ["Daily", "Several times a week", "Weekly", "Monthly or less", "Never"],
    )

    st.subheader("3. Optional: Interpreting Uncertainty Phrases (RQ3)")
    st.caption(
        "If an AI uses each phrase below, what percentage chance (0–100%) do you think the answer is correct?"
    )
    rq3_ratings = {}
    for phrase in HEDGE_PHRASES:
        rq3_ratings[phrase] = st.slider(
            f'"{phrase}"', 0, 100, 50, key=f"rq3_{phrase}"
        )

    submit_disabled = (not mother_tongue.strip()) or (age_group is None)
    if st.button("Submit Final Responses", disabled=submit_disabled, type="primary"):
        survey_payload = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "rating_hedge_annoying_to_useful": rating_hedge,
            "rating_badge_annoying_to_useful": rating_badge,
            "rating_caveat_annoying_to_useful": rating_caveat,
            "trust_overall": trust_overall,
            "age_group": age_group,
            "mother_tongue": mother_tongue.strip(),
            "ai_use_frequency": ai_freq,
            "rq3": rq3_ratings,
        }

        log_row_to_google_sheet(
            {
                "participant_id": st.session_state.participant_id,
                "record_type": "survey",
                "survey_summary": json.dumps(survey_payload),
            }
        )

        st.session_state.stage = "done"
        st.rerun()


# --- STAGE 4: COMPLETION ---
elif st.session_state.stage == "done":
    st.title("Study Complete")
    st.success(
        "Thank you for participating! Your responses have been recorded automatically. "
        "You may now close this browser tab."
    )
