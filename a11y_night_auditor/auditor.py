"""Deterministic HTML/WCAG accessibility auditor using Python's stdlib parser."""

from __future__ import annotations

import hashlib
from html.parser import HTMLParser
from pathlib import Path

from .models import Finding, RiskLevel

_HTML_EXTENSIONS = frozenset({".html", ".htm"})
_EXCLUDED_DIRS = frozenset({".git", ".venv", "node_modules", "__pycache__", "runs", "reports"})
_FORM_TAGS_REQUIRING_LABEL = frozenset({"input", "select", "textarea"})
_NON_LABEL_INPUT_TYPES = frozenset({"hidden", "submit", "button", "reset", "image"})


def make_fingerprint(source: str, rule_id: str, rel_path: str, line: int) -> str:
    """Create a stable deduplication key for a finding."""
    raw = f"{source}:{rule_id}:{rel_path}:{line}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


class _AccessibilityHTMLParser(HTMLParser):
    """Lightweight HTML parser that collects WCAG & Sonar-aligned violations."""

    def __init__(self, rel_path: str) -> None:
        super().__init__(convert_charrefs=True)
        self.rel_path = rel_path
        self.findings: list[Finding] = []
        self.has_html_tag = False
        self.html_has_lang = False
        self.html_line = 1
        self.has_title = False
        self.has_main = False
        self.last_heading_level = 0
        self.label_fors: set[str] = set()
        self.inputs: list[tuple[int, dict[str, str]]] = []
        self.pending_buttons: list[dict[str, object]] = []
        self.pending_links: list[dict[str, object]] = []
        self.in_label = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        line, _ = self.getpos()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag_lower == "html":
            self._check_html_tag(line, attr_map)
        elif tag_lower == "title":
            self.has_title = True
        elif tag_lower == "main":
            self.has_main = True
        elif tag_lower == "img":
            self._check_img(line, attr_map)
        elif tag_lower == "label":
            self.in_label = True
            for_attr = attr_map.get("for", "").strip()
            if for_attr:
                self.label_fors.add(for_attr)
        elif tag_lower in _FORM_TAGS_REQUIRING_LABEL:
            self._collect_form_control(tag_lower, line, attr_map)
        elif tag_lower == "button":
            self.pending_buttons.append(
                {"line": line, "attrs": attr_map, "text": ""}
            )
        elif tag_lower == "a":
            self.pending_links.append(
                {"line": line, "attrs": attr_map, "text": ""}
            )
        elif len(tag_lower) == 2 and tag_lower[0] == "h" and tag_lower[1].isdigit():
            self._check_heading(int(tag_lower[1]), line)

        self._check_positive_tabindex(tag_lower, line, attr_map)

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower == "label":
            self.in_label = False
        elif tag_lower == "button" and self.pending_buttons:
            self._finalize_button(self.pending_buttons.pop())
        elif tag_lower == "a" and self.pending_links:
            self._finalize_link(self.pending_links.pop())

    def handle_data(self, data: str) -> None:
        if self.pending_buttons:
            self.pending_buttons[-1]["text"] = f"{self.pending_buttons[-1]['text']}{data}"
        if self.pending_links:
            self.pending_links[-1]["text"] = f"{self.pending_links[-1]['text']}{data}"

    def finalize(self) -> list[Finding]:
        """Run document-level and cross-element checks after parsing completes."""
        if self.has_html_tag and not self.html_has_lang:
            self._add(
                rule_id="A11Y_HTML_LANG",
                line=self.html_line,
                severity="HIGH",
                risk=RiskLevel.LOW,
                auto_fixable=True,
                wcag_ref="WCAG 3.1.1 (Level A)",
                message="Document <html> element is missing a lang attribute.",
                suggestion='Add lang="en" to the opening <html> tag.',
            )
        if not self.has_title:
            self._add(
                rule_id="A11Y_MISSING_TITLE",
                line=1,
                severity="MEDIUM",
                risk=RiskLevel.LOW,
                auto_fixable=True,
                wcag_ref="WCAG 2.4.2 (Level A)",
                message="Document is missing a descriptive <title> element.",
                suggestion="Add a concise <title> inside <head>.",
            )
        if not self.has_main:
            self._add(
                rule_id="A11Y_MISSING_MAIN_LANDMARK",
                line=1,
                severity="LOW",
                risk=RiskLevel.HIGH,
                auto_fixable=False,
                wcag_ref="WCAG 1.3.1 (Level A)",
                message="Page is missing a <main> landmark region for screen readers.",
                suggestion="Wrap primary page content in a single <main> element.",
            )

        for line, attr_map in self.inputs:
            control_id = attr_map.get("id", "").strip()
            has_aria = bool(
                attr_map.get("aria-label", "").strip()
                or attr_map.get("aria-labelledby", "").strip()
            )
            if has_aria or (control_id and control_id in self.label_fors):
                continue
            self._add(
                rule_id="A11Y_UNLABELED_CONTROL",
                line=line,
                severity="HIGH",
                risk=RiskLevel.LOW,
                auto_fixable=True,
                wcag_ref="WCAG 1.3.1 / 4.1.2 (Level A)",
                message="Form control lacks an associated <label> or aria-label.",
                suggestion="Add a descriptive aria-label attribute or pair with <label for='...'>.",
            )
        return self.findings

    def _check_html_tag(self, line: int, attr_map: dict[str, str]) -> None:
        self.has_html_tag = True
        self.html_line = line
        self.html_has_lang = bool(attr_map.get("lang", "").strip())

    def _check_img(self, line: int, attr_map: dict[str, str]) -> None:
        if "alt" not in attr_map:
            self._add(
                rule_id="A11Y_IMG_MISSING_ALT",
                line=line,
                severity="HIGH",
                risk=RiskLevel.HIGH,
                auto_fixable=False,
                wcag_ref="WCAG 1.1.1 (Level A)",
                message="Image <img> is missing an alt attribute; human context is needed.",
                suggestion="Provide meaningful alt text (or alt=\"\" if purely decorative).",
            )

    def _collect_form_control(
        self, tag_lower: str, line: int, attr_map: dict[str, str]
    ) -> None:
        if self.in_label:
            return
        if tag_lower == "input" and attr_map.get("type", "").lower() in _NON_LABEL_INPUT_TYPES:
            return
        self.inputs.append((line, attr_map))

    def _check_heading(self, level: int, line: int) -> None:
        if self.last_heading_level and level > self.last_heading_level + 1:
            self._add(
                rule_id="A11Y_SKIPPED_HEADING",
                line=line,
                severity="MEDIUM",
                risk=RiskLevel.LOW,
                auto_fixable=True,
                wcag_ref="WCAG 1.3.1 (Level A)",
                message=(
                    f"Heading level jumped from <h{self.last_heading_level}> to <h{level}>."
                ),
                suggestion=(
                    f"Adjust heading to <h{self.last_heading_level + 1}> to preserve document outline."
                ),
            )
        self.last_heading_level = level

    def _check_positive_tabindex(
        self, tag_lower: str, line: int, attr_map: dict[str, str]
    ) -> None:
        raw = attr_map.get("tabindex", "").strip()
        if not raw:
            return
        try:
            value = int(raw)
        except ValueError:
            return
        if value > 0:
            self._add(
                rule_id="A11Y_POSITIVE_TABINDEX",
                line=line,
                severity="MEDIUM",
                risk=RiskLevel.LOW,
                auto_fixable=True,
                wcag_ref="WCAG 2.4.3 (Level A)",
                message=f"<{tag_lower}> uses tabindex=\"{value}\", breaking natural keyboard order.",
                suggestion='Replace positive tabindex with tabindex="0" or remove it.',
            )

    def _finalize_button(self, entry: dict[str, object]) -> None:
        attrs = entry["attrs"]
        text = str(entry["text"]).strip()
        line = int(entry["line"])
        assert isinstance(attrs, dict)
        if text or attrs.get("aria-label", "").strip() or attrs.get("aria-labelledby", "").strip():
            return
        self._add(
            rule_id="A11Y_EMPTY_BUTTON",
            line=line,
            severity="CRITICAL",
            risk=RiskLevel.LOW,
            auto_fixable=True,
            wcag_ref="WCAG 4.1.2 (Level A)",
            message="Icon/empty <button> has no accessible name for screen readers.",
            suggestion="Add a concise aria-label describing the button action.",
        )

    def _finalize_link(self, entry: dict[str, object]) -> None:
        attrs = entry["attrs"]
        text = str(entry["text"]).strip()
        line = int(entry["line"])
        assert isinstance(attrs, dict)
        if text or attrs.get("aria-label", "").strip() or attrs.get("aria-labelledby", "").strip():
            return
        self._add(
            rule_id="A11Y_EMPTY_LINK",
            line=line,
            severity="HIGH",
            risk=RiskLevel.LOW,
            auto_fixable=True,
            wcag_ref="WCAG 2.4.4 (Level A)",
            message="Anchor <a> element has no accessible link text.",
            suggestion="Add visible link text or an aria-label attribute.",
        )

    def _add(
        self,
        *,
        rule_id: str,
        line: int,
        severity: str,
        risk: RiskLevel,
        auto_fixable: bool,
        wcag_ref: str,
        message: str,
        suggestion: str,
    ) -> None:
        self.findings.append(
            Finding(
                fingerprint=make_fingerprint("wcag-local", rule_id, self.rel_path, line),
                rule_id=rule_id,
                source="wcag-local",
                file_path=self.rel_path,
                line=line,
                severity=severity,
                risk=risk,
                message=message,
                suggestion=suggestion,
                auto_fixable=auto_fixable,
                wcag_ref=wcag_ref,
            )
        )


def scan_html_file(file_path: Path, root_dir: Path) -> list[Finding]:
    """Scan a single HTML file and return deterministic WCAG findings."""
    rel_path = file_path.relative_to(root_dir).as_posix()
    content = file_path.read_text(encoding="utf-8", errors="replace")
    parser = _AccessibilityHTMLParser(rel_path)
    parser.feed(content)
    parser.close()
    return parser.finalize()


def scan_directory(target_dir: Path) -> list[Finding]:
    """Recursively scan all HTML files in ``target_dir``."""
    findings: list[Finding] = []
    if not target_dir.exists():
        return findings
    for path in sorted(target_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in _HTML_EXTENSIONS:
            continue
        if any(part in _EXCLUDED_DIRS for part in path.parts):
            continue
        findings.extend(scan_html_file(path, target_dir))
    return findings
