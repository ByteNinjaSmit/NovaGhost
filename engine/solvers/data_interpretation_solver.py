"""
NovaGhost — Data Interpretation Solver.
Analyzes Bar Graphs (Horizontal & Vertical), Pie Charts, Line Graphs, Tables,
Combined Graphs, and Caselet-based questions.
Ensures exact extraction of values from legends, axis scales, units, and categories.
"""

import logging
from typing import Dict, Any
from engine.schemas import QuestionCategory, AssessmentFormat, StructuredAnswer

logger = logging.getLogger(__name__)


class DataInterpretationSolver:
    """Specialized solver for charts, graphs, tables, and data interpretation."""

    @classmethod
    def post_process(cls, data: Dict[str, Any]) -> StructuredAnswer:
        format_str = data.get("assessment_format", "MCQ")
        assessment_format = AssessmentFormat.NAT if format_str == "NAT" else AssessmentFormat.MCQ

        ans = StructuredAnswer(
            question_category=QuestionCategory.DATA_INTERPRETATION,
            subcategory=data.get("subcategory", "Data Interpretation"),
            assessment_format=assessment_format,
            is_image_options=False,
            option_label=data.get("option_label"),
            option_index=data.get("option_index"),
            total_options=int(data.get("total_options") or 4),
            numerical_value=str(data["numerical_value"]).strip() if data.get("numerical_value") is not None else None,
            full_answer=str(data.get("full_answer") or data.get("numerical_value") or data.get("option_label") or "").strip(),
            confidence=float(data.get("confidence", 0.95)),
            needs_clarification=bool(data.get("needs_clarification", False)),
            missing_information=data.get("missing_information")
        )
        return ans
