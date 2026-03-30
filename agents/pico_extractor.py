"""
Agent 2 — PICOExtractorAgent
Extracts Population, Intervention, Comparison, Outcome from abstracts.
Uses Kosmos as primary LLM; falls back to Anthropic Claude if unavailable.
"""

import os
import json
import re
from typing import Dict, List, Optional
import anthropic
from dotenv import load_dotenv

load_dotenv()

PICO_PROMPT = """You are a clinical research assistant trained in evidence-based medicine.

Given the following abstract from a medical research paper, extract the PICO elements with precision:

ABSTRACT:
{abstract}

Return a JSON object with exactly these keys:
- "population": The patient group studied (age, condition, setting)
- "intervention": The treatment, drug, or procedure being tested
- "comparison": The control or comparator (placebo, standard care, etc.)
- "outcome": The primary and secondary outcomes measured
- "study_design": One of [RCT, cohort, case-control, cross-sectional, meta-analysis, case-report, other]
- "sample_size": Integer or null if not reported
- "follow_up_duration": String or null
- "pico_confidence": Float 0.0-1.0 reflecting your extraction confidence

If an element is not present in the abstract, use null. Do not invent information not in the text.
Return ONLY the JSON object, no other text."""


class PICOExtractorAgent:
    """
    Agent 2: Extracts structured PICO elements from paper abstracts.

    Primary: Kosmos (via kosmos-agent CLI or API)
    Fallback: Anthropic Claude API
    """

    def __init__(self):
        self.anthropic_client = anthropic.Anthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY", "")
        )
        self.model = "claude-sonnet-4-20250514"

    def run(self, papers: List[Dict], progress_callback=None) -> List[Dict]:
        """
        Runs PICO extraction on all papers.
        Returns papers enriched with 'pico' key.
        """
        enriched = []
        total = len(papers)

        for i, paper in enumerate(papers):
            if progress_callback:
                progress_callback(
                    f"🧬 Agent 2: Extracting PICO [{i+1}/{total}] — {paper['title'][:50]}..."
                )

            pico = self._extract_pico(paper["abstract"])
            paper["pico"] = pico
            enriched.append(paper)

        low_confidence = [
            p for p in enriched
            if p["pico"].get("pico_confidence", 1.0) < 0.6
        ]
        if progress_callback and low_confidence:
            progress_callback(
                f"⚠️  Agent 2: {len(low_confidence)} papers flagged for low PICO confidence (<0.6)"
            )

        return enriched

    def _extract_pico(self, abstract: str) -> Dict:
        """Call LLM to extract PICO from a single abstract."""
        if not abstract or len(abstract) < 50:
            return self._empty_pico()

        prompt = PICO_PROMPT.format(abstract=abstract[:3000])

        try:
            # Try Kosmos first (uncomment when Kosmos is configured)
            # return self._call_kosmos(prompt)
            return self._call_anthropic(prompt)
        except Exception as e:
            print(f"[PICOExtractorAgent] LLM error: {e}")
            return self._rule_based_fallback(abstract)

    def _call_anthropic(self, prompt: str) -> Dict:
        """Call Anthropic Claude API for PICO extraction."""
        response = self.anthropic_client.messages.create(
            model=self.model,
            max_tokens=600,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        # Strip markdown fences if present
        raw = re.sub(r"```json|```", "", raw).strip()
        return json.loads(raw)

    def _call_kosmos(self, prompt: str) -> Dict:
        """
        Call Kosmos agent API.
        Replace this with actual Kosmos SDK call when available.

        Example Kosmos call:
            import kosmos
            agent = kosmos.Agent(model="kosmos-2", api_key=os.getenv("KOSMOS_API_KEY"))
            result = agent.run(prompt)
            return json.loads(result)
        """
        raise NotImplementedError("Kosmos integration — configure KOSMOS_API_KEY and SDK")

    def _rule_based_fallback(self, abstract: str) -> Dict:
        """Simple heuristic PICO extraction when LLM unavailable."""
        text_lower = abstract.lower()

        study_design = "other"
        if any(kw in text_lower for kw in ["randomized", "randomised", "rct", "double-blind"]):
            study_design = "RCT"
        elif "cohort" in text_lower:
            study_design = "cohort"
        elif "meta-analysis" in text_lower or "systematic review" in text_lower:
            study_design = "meta-analysis"
        elif "case-control" in text_lower:
            study_design = "case-control"

        # Sample size heuristic
        sample_size = None
        match = re.search(r'\bn\s*=\s*(\d+)', text_lower)
        if not match:
            match = re.search(r'(\d{2,5})\s+(?:patients|participants|subjects|adults)', text_lower)
        if match:
            try:
                sample_size = int(match.group(1))
            except ValueError:
                pass

        return {
            "population": "See abstract",
            "intervention": "See abstract",
            "comparison": "See abstract",
            "outcome": "See abstract",
            "study_design": study_design,
            "sample_size": sample_size,
            "follow_up_duration": None,
            "pico_confidence": 0.4,  # Flag as low confidence
        }

    def _empty_pico(self) -> Dict:
        return {
            "population": None,
            "intervention": None,
            "comparison": None,
            "outcome": None,
            "study_design": "other",
            "sample_size": None,
            "follow_up_duration": None,
            "pico_confidence": 0.0,
        }
