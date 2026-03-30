"""
Agent 3 — QualityScorerAgent
Scores study quality using Cochrane RoB 2.0 criteria and GRADE framework.
"""

import os
import json
import re
from typing import Dict, List
import anthropic
from dotenv import load_dotenv

load_dotenv()

QUALITY_PROMPT = """You are a systematic review methodologist trained in Cochrane Risk of Bias (RoB 2.0) criteria.

Given this study summary:
Title: {title}
Study design: {study_design}
Sample size: {sample_size}
Abstract excerpt: {abstract}

Score the study. Return JSON with exactly these keys:
- "randomization_bias": "low" | "some_concern" | "high" | "not_applicable"
- "allocation_concealment": "low" | "some_concern" | "high" | "not_applicable"
- "blinding_bias": "low" | "some_concern" | "high" | "not_applicable"
- "attrition_bias": "low" | "some_concern" | "high" | "not_applicable"
- "reporting_bias": "low" | "some_concern" | "high" | "not_applicable"
- "overall_quality": "high" | "moderate" | "low" | "very_low"
- "quality_rationale": "Brief 1-sentence explanation"
- "evidence_grade": "A" | "B" | "C" | "D"

Base your assessment only on what is inferable from the information provided.
Return ONLY the JSON object."""


class QualityScorerAgent:
    """
    Agent 3: Scores each study on Cochrane RoB 2.0 + GRADE evidence levels.
    """

    def __init__(self):
        self.anthropic_client = anthropic.Anthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY", "")
        )
        self.model = "claude-sonnet-4-20250514"

    def run(self, papers: List[Dict], progress_callback=None) -> List[Dict]:
        """
        Score all papers. Returns papers enriched with 'quality' key.
        Excludes papers with pico_confidence < 0.6.
        """
        scored = []
        excluded = []
        total = len(papers)

        for i, paper in enumerate(papers):
            pico = paper.get("pico", {})
            confidence = pico.get("pico_confidence", 1.0)

            if confidence < 0.6:
                paper["quality"] = None
                paper["excluded"] = True
                paper["exclusion_reason"] = f"Low PICO confidence ({confidence:.2f})"
                excluded.append(paper)
                if progress_callback:
                    progress_callback(
                        f"⛔ Agent 3: Excluding '{paper['title'][:45]}...' (low confidence)"
                    )
                continue

            if progress_callback:
                progress_callback(
                    f"📊 Agent 3: Quality scoring [{i+1}/{total}] — {paper['title'][:45]}..."
                )

            quality = self._score_quality(paper)
            paper["quality"] = quality
            paper["excluded"] = False
            scored.append(paper)

        if progress_callback:
            progress_callback(
                f"✅ Agent 3: {len(scored)} papers scored, {len(excluded)} excluded"
            )

        return scored + excluded

    def _score_quality(self, paper: Dict) -> Dict:
        """Score a single paper using LLM or rule-based fallback."""
        pico = paper.get("pico", {})
        try:
            return self._call_llm_scorer(paper, pico)
        except Exception as e:
            print(f"[QualityScorerAgent] LLM error: {e}")
            return self._rule_based_scorer(pico)

    def _call_llm_scorer(self, paper: Dict, pico: Dict) -> Dict:
        """Call Anthropic to score study quality."""
        prompt = QUALITY_PROMPT.format(
            title=paper.get("title", ""),
            study_design=pico.get("study_design", "unknown"),
            sample_size=pico.get("sample_size", "not reported"),
            abstract=paper.get("abstract", "")[:1500],
        )
        response = self.anthropic_client.messages.create(
            model=self.model,
            max_tokens=400,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        raw = re.sub(r"```json|```", "", raw).strip()
        return json.loads(raw)

    def _rule_based_scorer(self, pico: Dict) -> Dict:
        """Heuristic quality scoring when LLM unavailable."""
        design = pico.get("study_design", "other")
        n = pico.get("sample_size") or 0

        if design == "RCT":
            grade = "A" if n > 200 else "B"
            overall = "high" if n > 200 else "moderate"
            rand_bias = "low"
        elif design == "meta-analysis":
            grade = "A"
            overall = "high"
            rand_bias = "low"
        elif design == "cohort":
            grade = "B"
            overall = "moderate"
            rand_bias = "not_applicable"
        elif design in ("case-control", "cross-sectional"):
            grade = "C"
            overall = "low"
            rand_bias = "not_applicable"
        else:
            grade = "D"
            overall = "very_low"
            rand_bias = "not_applicable"

        return {
            "randomization_bias": rand_bias,
            "allocation_concealment": "some_concern" if design == "RCT" else "not_applicable",
            "blinding_bias": "some_concern",
            "attrition_bias": "some_concern",
            "reporting_bias": "some_concern",
            "overall_quality": overall,
            "quality_rationale": f"Rule-based assessment: {design}, n={n}",
            "evidence_grade": grade,
        }

    @staticmethod
    def grade_distribution(papers: List[Dict]) -> Dict[str, int]:
        """Count papers by evidence grade for visualization."""
        dist = {"A": 0, "B": 0, "C": 0, "D": 0, "excluded": 0}
        for p in papers:
            if p.get("excluded"):
                dist["excluded"] += 1
            elif p.get("quality"):
                grade = p["quality"].get("evidence_grade", "D")
                dist[grade] = dist.get(grade, 0) + 1
        return dist
