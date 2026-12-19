"""Semantic admission checks for factory WorkOrders."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from wow_forever_factory.admission.validator import WorkOrderSchemaValidator


@dataclass(frozen=True)
class QuestionBlock:
    """A blocking question that requires user input."""

    field: str
    prompt: str
    options: tuple[str, ...]
    guessing_cost: str


@dataclass(frozen=True)
class AdmissionResult:
    """Result of the WorkOrder admission process."""

    status: Literal["accepted", "needs_user_input", "invalid_work_order"]
    questions: tuple[QuestionBlock, ...] = ()
    errors: tuple[str, ...] = ()


class AdmissionService:
    """Combine structural and semantic WorkOrder validation."""

    SUBJECTIVE_TERMS = (
        "agradable",
        "bonito",
        "bonita",
        "intuitivo",
        "intuitiva",
        "facil",
        "amigable",
        "moderno",
        "moderna",
        "atractivo",
        "atractiva",
        "elegante",
    )

    SHA256_PATTERN = re.compile(r"^[a-fA-F0-9]{64}$")

    VERIFICATION_PATTERN = re.compile(
        r"^(test|metric|oracle|check):[A-Za-z0-9_.:/-]+$",
        re.IGNORECASE,
    )

    def __init__(
        self,
        schema_validator: WorkOrderSchemaValidator,
        project_root: Path | None = None,
    ) -> None:
        self.schema_validator = schema_validator
        self.project_root = project_root.resolve() if project_root is not None else None

    def admit(self, work_order: dict[str, Any]) -> AdmissionResult:
        """Validate a WorkOrder and identify blocking questions."""
        structural_errors = self.schema_validator.validate(work_order)

        if structural_errors:
            return AdmissionResult(
                status="invalid_work_order",
                errors=tuple(structural_errors),
            )

        questions: list[QuestionBlock] = []

        self._check_run_budget(work_order, questions)
        self._check_acceptance(work_order, questions)
        self._check_sources(work_order, questions)

        if questions:
            return AdmissionResult(
                status="needs_user_input",
                questions=tuple(questions),
            )

        return AdmissionResult(status="accepted")

    def _check_run_budget(
        self,
        work_order: dict[str, Any],
        questions: list[QuestionBlock],
    ) -> None:
        """Require an explicitly defined execution cost limit."""
        cost = work_order["budget"]["run"]["cost_usd"]

        if cost is None:
            questions.append(
                QuestionBlock(
                    field="budget.run.cost_usd",
                    prompt="¿Cuál es el presupuesto máximo aprobado para esta corrida?",
                    options=(
                        "Indicar el límite máximo aprobado en USD.",
                        "Adjuntar el presupuesto aprobado y su monto.",
                    ),
                    guessing_cost=(
                        "Adivinar podría autorizar un gasto no aprobado "
                        "o bloquear una ejecución legítima."
                    ),
                )
            )

    def _check_acceptance(
        self,
        work_order: dict[str, Any],
        questions: list[QuestionBlock],
    ) -> None:
        """Reject subjective or unverifiable acceptance criteria."""
        acceptance = work_order.get("acceptance", [])

        for index, item in enumerate(acceptance):
            criterion = item["criterion"].casefold()
            normalized = (
                criterion.replace("á", "a")
                .replace("é", "e")
                .replace("í", "i")
                .replace("ó", "o")
                .replace("ú", "u")
            )
            verification = item["verification"].strip()

            subjective = any(
                re.search(rf"\b{term}\b", normalized) for term in self.SUBJECTIVE_TERMS
            )
            verifiable = bool(self.VERIFICATION_PATTERN.fullmatch(verification))

            if subjective or not verifiable:
                questions.append(
                    QuestionBlock(
                        field=f"acceptance[{index}]",
                        prompt=(
                            f"El criterio {item['id']} necesita una condición "
                            "observable y una verificación reproducible."
                        ),
                        options=(
                            "Reformular el criterio con un resultado esperado observable.",
                            "Definir una prueba o métrica con identificador y resultado pass/fail.",
                        ),
                        guessing_cost=(
                            "Sin una condición verificable, la fábrica podría "
                            "aprobar o rechazar el trabajo arbitrariamente."
                        ),
                    )
                )

    def _check_sources(
        self,
        work_order: dict[str, Any],
        questions: list[QuestionBlock],
    ) -> None:
        """Resolve source files and verify their declared SHA-256."""
        sources = work_order.get("sources", [])

        for index, source in enumerate(sources):
            source_ref = source["source_ref"].strip()
            authority = source["authority"].strip()
            sha256 = source["sha256"].strip()
            reason: str | None = None

            if not source_ref or not authority:
                reason = "La referencia y autoridad de la fuente son obligatorias."
            elif not self.SHA256_PATTERN.fullmatch(sha256):
                reason = "El SHA-256 declarado no tiene un formato válido."
            elif self.project_root is None:
                reason = "No se configuró la raíz para resolver esta fuente."
            else:
                relative_path = Path(source_ref)

                if relative_path.is_absolute():
                    reason = "La referencia de la fuente debe ser relativa."
                else:
                    try:
                        source_path = (self.project_root / relative_path).resolve(strict=True)
                        source_path.relative_to(self.project_root)

                        if not source_path.is_file():
                            reason = "La referencia no apunta a un archivo."
                        else:
                            actual_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()

                            if actual_hash.casefold() != sha256.casefold():
                                reason = (
                                    "El SHA-256 declarado no coincide con el contenido del archivo."
                                )
                    except ValueError:
                        reason = "La referencia intenta salir de la raíz del proyecto."
                    except (OSError, RuntimeError):
                        reason = "No se encontró la fuente o no pudo leerse."

            if reason is not None:
                questions.append(
                    QuestionBlock(
                        field=f"sources[{index}]",
                        prompt=reason,
                        options=(
                            "Proporcionar una referencia válida y su autoridad.",
                            "Incorporar el archivo original con su SHA-256 correcto.",
                        ),
                        guessing_cost=(
                            "Una fuente inexistente o alterada puede introducir "
                            "evidencia incorrecta y romper la trazabilidad."
                        ),
                    )
                )
