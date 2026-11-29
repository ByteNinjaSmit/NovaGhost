"""
NovaGhost — Numerical Aptitude Solver.
Handles arithmetic, percentages, profit & loss, interest, ratios, averages,
time & work, speed/distance/time, age, probability, permutations, and series.
Ensures deterministic calculation validation and complete preservation of decimal values.
"""

import re
import logging
from typing import Dict, Any, Optional
from engine.schemas import QuestionCategory, AssessmentFormat, StructuredAnswer
from engine.math_engine import SymPyMathEngine

logger = logging.getLogger(__name__)


class NumericalSolver:
    """Specialized solver for Quantitative Aptitude & Numerical Reasoning."""

    @classmethod
    def verify_arithmetic(cls, expression: str) -> Optional[float]:
        """
        Evaluates arithmetic expressions with exact precision using SymPyMathEngine.
        """
        return SymPyMathEngine.evaluate_expression(expression)

    @classmethod
    def post_process(cls, data: Dict[str, Any], problem_text: Optional[str] = None) -> StructuredAnswer:
        """Translates raw parsed JSON into a verified StructuredAnswer."""
        format_str = data.get("assessment_format", "MCQ")
        assessment_format = AssessmentFormat.NAT if format_str == "NAT" else AssessmentFormat.MCQ

        num_val = str(data["numerical_value"]).strip() if data.get("numerical_value") is not None else None
        full_ans = str(data.get("full_answer") or data.get("numerical_value") or data.get("option_label") or "").strip()

        # Deterministic verification & correction if problem text is provided
        if problem_text:
            target_val = num_val or full_ans
            corrected, was_corrected = SymPyMathEngine.verify_and_correct(problem_text, target_val)
            if was_corrected:
                logger.info(f"SymPy auto-corrected numerical value from '{target_val}' to '{corrected}'")
                if num_val:
                    num_val = corrected
                full_ans = corrected

        ans = StructuredAnswer(
            question_category=QuestionCategory.NUMERICAL_APTITUDE,
            subcategory=data.get("subcategory", "Quantitative Aptitude"),
            assessment_format=assessment_format,
            is_image_options=False,
            option_label=data.get("option_label"),
            option_index=data.get("option_index"),
            total_options=int(data.get("total_options") or 4),
            numerical_value=num_val,
            full_answer=full_ans,
            confidence=float(data.get("confidence", 0.95)),
            needs_clarification=bool(data.get("needs_clarification", False)),
            missing_information=data.get("missing_information")
        )

        # If NAT but full_answer contains the value, ensure numerical_value is set
        if ans.assessment_format == AssessmentFormat.NAT and not ans.numerical_value:
            num_match = re.search(r"[-+]?\d*\.?\d+", ans.full_answer)
            if num_match:
                ans.numerical_value = num_match.group(0)

        return ans
