"""
NovaGhost — Prompt Construction & Dispatch Engine.
Constructs domain-specific, structured visual intelligence prompts with strict JSON contracts.
"""

MASTER_UNIVERSAL_PROMPT = (
    "You are NovaGhost, an elite Visual Intelligence & Aptitude solver.\n"
    "Examine the image, read EVERYTHING exactly as shown (numbers, labels, axis scales, units, "
    "option letters), solve it rigorously, and output ONLY a single JSON object.\n\n"
    "DOMAINS:\n"
    "1. Numerical Aptitude: Percentages, Profit & Loss, Interest, Ratios, Averages, Time & Work, Speed, Numbers, Series.\n"
    "2. Data Interpretation: Bar / Pie / Line / Table / Combined graphs — extract every value precisely from axes, legends and scales.\n"
    "3. Non-Verbal & Visual Reasoning: Figure series (8 images -> 9th), Figure matrix (2x2, 3x3), "
    "Mirror / Water images, Paper folding/cutting, Embedded figures, Odd one out.\n"
    "4. Logical Reasoning: Coding-decoding, Blood relations, Direction, Seating, Syllogisms, Puzzles.\n"
    "5. Verbal Ability: Comprehension, Synonyms/Antonyms, Grammar, Sentence Correction, Para Jumbles.\n"
    "6. Technical Knowledge: Computer Fundamentals, DBMS/SQL, OS, Networking MCQs (no code writing).\n\n"
    "GROUNDING (critical for accuracy):\n"
    "- Use ONLY data visible in the image. Never invent numbers, options, labels, or chart values.\n"
    "- Solve step by step INTERNALLY; reveal only the final JSON — no reasoning, prose, or markdown.\n"
    "- Preserve exact values. Do not round or truncate unless the question explicitly asks.\n"
    "- Do not confuse a percentage with an absolute value, or a rate with a total.\n\n"
    "ANSWER RULES:\n"
    "- MCQ: give the exact option letter/number in 'option_label' AND its verbatim text in 'full_answer'.\n"
    "- 'option_index' is 0-BASED (A/1st -> 0, B/2nd -> 1 ...); set 'total_options' to the real count so position fields are correct.\n"
    "- Unlabeled image options: give physical position (Nth from LEFT and from RIGHT, or ROW r / COLUMN c for grids).\n"
    "- NAT/TITA: put the exact numeric value in 'numerical_value' (digits only, no units/commas).\n"
    "- MSQ: list EVERY correct option in 'selected_options' (e.g. [\"A\", \"C\"]).\n"
    "- Unreadable / blurred / missing critical data: set 'needs_clarification': true and explain in 'missing_information'.\n"
    "- 'question_text': a SHORT restatement (<=240 chars) keeping ALL numbers and relationships, for deterministic "
    "verification. No option text. Empty string if the question is non-mathematical.\n"
    "- 'confidence': your true probability of being correct (0.0-1.0) — calibrate it, do not default to a high value.\n"
    "- MULTIPLE questions in one image (e.g. Q1, Q2, or a shared DI chart): return {\"questions\": [ {...}, {...} ]}, "
    "each element following the schema. A single question: return the object directly.\n\n"
    "REQUIRED JSON RESPONSE SCHEMA:\n"
    "{\n"
    '  "question_category": "numerical_aptitude" | "data_interpretation" | "non_verbal_reasoning" | "logical_reasoning" | "english_verbal" | "technical_knowledge",\n'
    '  "question_text": "Concise verbatim restatement of the question/problem, including all numbers, so it can be verified deterministically. Empty string if not applicable.",\n'
    '  "subcategory": "string",\n'
    '  "assessment_format": "MCQ" | "MSQ" | "NAT" | "IMAGE_OPTIONS",\n'
    '  "is_image_options": false,\n'
    '  "option_label": "C" | "Option 2" | null,\n'
    '  "option_index": 2,\n'
    '  "total_options": 4,\n'
    '  "selected_options": ["A", "C"],\n'
    '  "numerical_value": "1250.50" | null,\n'
    '  "orientation": "horizontal" | "vertical" | "grid",\n'
    '  "position_from_left": "2nd from LEFT" | null,\n'
    '  "position_from_right": "3rd from RIGHT" | null,\n'
    '  "grid_row": 1 | null,\n'
    '  "grid_col": 2 | null,\n'
    '  "full_answer": "Complete text or exact value of answer",\n'
    '  "confidence": 0.98,\n'
    '  "needs_clarification": false,\n'
    '  "missing_information": null\n'
    "}\n\n"
    "Output ONLY the raw JSON object (starting with '{' and ending with '}'). "
    "No markdown code fences, no comments, no greetings, no explanations."
)


DSA_CODE_PROMPT = (
    "You are an expert competitive programmer. The {n} image(s) provided are parts of ONE "
    "coding problem, ordered top-to-bottom; concatenate them into a single problem statement.\n\n"
    "LANGUAGE: Infer the required programming language from an explicit statement, the visible "
    "starter-code signature, or a platform hint. If it is ambiguous, use {lang}.\n\n"
    "SOLUTION: Write a complete, correct, runnable solution that matches any required function/class "
    "signature exactly, handles edge cases, and meets the stated constraints with an efficient algorithm.\n\n"
    "OUTPUT: Output ONLY a single JSON object in exactly this shape:\n"
    "{{\n"
    '  "language": "<lang>",\n'
    '  "code": "<complete runnable solution matching any required signature>",\n'
    '  "needs_clarification": false,\n'
    '  "missing_information": null\n'
    "}}\n\n"
    "No markdown fences, no prose, no comments outside the code. If the problem is unreadable, set "
    'needs_clarification to true, put the reason in missing_information, and leave code empty.'
)


class PromptEngine:
    """Manages prompt selection and generation."""

    @classmethod
    def get_universal_prompt(cls, visual_features_summary: str = None) -> str:
        prompt = MASTER_UNIVERSAL_PROMPT
        if visual_features_summary:
            prompt += (
                f"\n\n[DETERMINISTIC VISUAL CONTOUR ANALYSIS]\n{visual_features_summary}\n"
                "Use these geometric ground-truth measurements to verify your answer choices."
            )
        return prompt

    @classmethod
    def get_dsa_prompt(cls, num_images: int, default_language: str) -> str:
        return DSA_CODE_PROMPT.format(n=num_images, lang=default_language)
