"""
NovaGhost — Verbal Reasoning & English Ability Solver.
Specializes in Reading Comprehension, Synonyms, Antonyms, Sentence Correction,
Fill in the Blanks, Grammar, Para Jumbles, Error Detection, and Vocabulary.
Preserves exact spelling and complete option text.
"""

import logging
from typing import Dict, Any
from engine.schemas import QuestionCategory, AssessmentFormat, StructuredAnswer

logger = logging.getLogger(__name__)


class VerbalReasoningSolver:
    """Specialized solver for English Language & Verbal Ability."""

    @classmethod
    def post_process(cls, data: Dict[str, Any]) -> StructuredAnswer:
        opt_lbl = str(data.get("option_label") or "A").strip()
        full = str(data.get("full_answer") or opt_lbl).strip()

        ans = StructuredAnswer(
            question_category=QuestionCategory.ENGLISH_VERBAL,
            subcategory=data.get("subcategory", "Verbal Ability"),
            assessment_format=AssessmentFormat.MCQ,
            is_image_options=False,
            option_label=opt_lbl,
            option_index=data.get("option_index"),
            total_options=int(data.get("total_options") or 4),
            full_answer=full,
            confidence=float(data.get("confidence", 0.95)),
            needs_clarification=bool(data.get("needs_clarification", False)),
            missing_information=data.get("missing_information")
        )
        return ans
