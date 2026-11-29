"""
NovaGhost — Figure Series & Non-Verbal Reasoning Solver.
Analyzes 8-image sequences to find the 9th missing image, progressive transformations,
rotations, reflections, movements, shading, and shape counts.
Compares every available option before selecting the exact option number and physical position.
"""

import logging
from typing import Dict, Any
from engine.schemas import QuestionCategory, AssessmentFormat, StructuredAnswer, compute_positions

logger = logging.getLogger(__name__)


class FigureSeriesSolver:
    """Specialized solver for Figure Series, Sequences & Non-Verbal Transformations."""

    @classmethod
    def post_process(cls, data: Dict[str, Any]) -> StructuredAnswer:
        opt_idx = data.get("option_index")
        total = int(data.get("total_options") or 4)
        orientation = data.get("orientation", "horizontal")

        # Normalize option index if only label was provided
        if opt_idx is None and data.get("option_label"):
            lbl = str(data["option_label"]).lower()
            for i, char in enumerate(["a", "b", "c", "d", "e", "f"]):
                if char in lbl:
                    opt_idx = i
                    break
            if opt_idx is None:
                for i, char in enumerate(["1", "2", "3", "4", "5", "6"]):
                    if char in lbl:
                        opt_idx = i
                        break

        if opt_idx is None:
            opt_idx = 0

        pos = compute_positions(opt_idx, total, orientation)
        pos_left = data.get("position_from_left") or pos["position_from_left"]
        pos_right = data.get("position_from_right") or pos["position_from_right"]

        label = data.get("option_label")
        if not label:
            label = f"Option {opt_idx + 1}"

        full = data.get("full_answer")
        if not full or full == label:
            full = f"{label} – {pos_left}"

        ans = StructuredAnswer(
            question_category=QuestionCategory.NON_VERBAL_REASONING,
            subcategory="Figure Series",
            assessment_format=AssessmentFormat.IMAGE_OPTIONS,
            is_image_options=True,
            option_label=label,
            option_index=opt_idx,
            total_options=total,
            orientation=orientation,
            position_from_left=pos_left,
            position_from_right=pos_right,
            full_answer=full,
            confidence=float(data.get("confidence", 0.95)),
            needs_clarification=bool(data.get("needs_clarification", False)),
            missing_information=data.get("missing_information")
        )
        return ans
