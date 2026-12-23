"""Validation package: plain-Python checks for paper records."""

from app.validation.matrix import (
    STATUS_LABELS,
    STATUS_ORDER,
    build_matrix,
    failed_labels,
    matrix_for,
    summarize_validation,
    validate_papers,
)

__all__ = [
    "STATUS_LABELS",
    "STATUS_ORDER",
    "build_matrix",
    "failed_labels",
    "matrix_for",
    "summarize_validation",
    "validate_papers",
]
