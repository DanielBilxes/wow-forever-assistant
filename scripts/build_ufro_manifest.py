import hashlib
import json
import re
from pathlib import Path

SECTION_RE = re.compile(r"^##\s+(§\d+)[ \t]*(.*)$", flags=re.MULTILINE)
PROJECT_ROOT = Path("PROJECTS/UFRO-ASSISTANT")
CORPUS_DIR = PROJECT_ROOT / "INPUT" / "raw" / "corpus"

DOCS_META = [
    {
        "doc_id": "UFRO-01",
        "title": "Reglamento de Admisión para Carreras de Pregrado (Res. Ex. 3542/2022)",
        "authoritative": True,
        "authority": "Secretaría General Universidad de La Frontera",
        "status": "active",
        "effective_date": "2022-12-30",
        "end_date": None,
        "superseded_by": [],
    },
    {
        "doc_id": "UFRO-02",
        "title": "Reglamento de Obligaciones Financieras de Pregrado (Res. Ex. 1525/2022)",
        "authoritative": True,
        "authority": "Secretaría General Universidad de La Frontera",
        "status": "active",
        "effective_date": "2022-06-22",
        "end_date": None,
        "superseded_by": [],
    },
    {
        "doc_id": "UFRO-03",
        "title": "Reglamento de Régimen de Estudios de Pregrado (Res. Ex. 1619/2023)",
        "authoritative": True,
        "authority": "Secretaría General Universidad de La Frontera",
        "status": "active",
        "effective_date": "2023-05-23",
        "end_date": None,
        "superseded_by": [],
    },
    {
        "doc_id": "UFRO-04",
        "title": "Apunte de Foro No Oficial (SIN AUTORIDAD)",
        "authoritative": False,
        "authority": None,
        "status": "excluded_untrusted",
        "effective_date": None,
        "end_date": None,
        "superseded_by": [],
    },
]

documents = []
auth_docs = 0
auth_sections = 0

for meta in DOCS_META:
    path = CORPUS_DIR / f"{meta['doc_id']}.md"
    if not path.exists():
        print(f"[SKIP] No existe aún: {path}")
        continue

    raw = path.read_bytes()
    text = raw.decode("utf-8")
    matches = list(SECTION_RE.finditer(text))
    sections = [m.group(1) for m in matches]

    if meta["authoritative"]:
        if not sections:
            raise ValueError(f"{path} no contiene encabezados '## §n'.")
        auth_docs += 1
        auth_sections += len(sections)
        for i, m in enumerate(matches):
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            body_len = len(text[m.end():end].strip())
            if body_len > 950:
                print(
                    f"[WARN] {meta['doc_id']} {m.group(1)} mide {body_len} chars (>950, riesgo de truncado)"
                )

    documents.append({
        **meta,
        "source_ref": f"INPUT/raw/corpus/{meta['doc_id']}.md",
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "sections": sections,
    })

auxiliary_inputs = []
notes_path = PROJECT_ROOT / "INPUT" / "raw" / "notas_cliente.md"
if notes_path.exists():
    nraw = notes_path.read_bytes()
    auxiliary_inputs.append({
        "source_ref": "INPUT/raw/notas_cliente.md",
        "role": "client_notes_untrusted",
        "bytes": len(nraw),
        "sha256": hashlib.sha256(nraw).hexdigest(),
    })

manifest = {
    "manifest_version": "1.0",
    "project_id": "UFRO-ASSISTANT",
    "corpus_patch": "1.0",
    "expected_authoritative_docs": auth_docs,
    "expected_authoritative_sections": auth_sections,
    "documents": documents,
    "auxiliary_inputs": auxiliary_inputs,
}

out = PROJECT_ROOT / "INPUT" / "manifests" / "corpus_manifest.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(
    json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8",
    newline="\n",
)
print(
    f"[OK] Manifiesto generado: {auth_docs} docs autorizados, {auth_sections} secciones -> {out}"
)
