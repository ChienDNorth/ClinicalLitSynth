"""
Agent 4 — SynthesizerAgent
Generates PRISMA-compliant evidence table + clinical memo from scored papers.
"""

import os
import json
import re
from typing import Dict, List
import anthropic
from dotenv import load_dotenv

load_dotenv()

SYNTHESIS_PROMPT = """You are a senior clinical researcher writing a PRISMA-compliant systematic review.

PICO Research Question:
{pico_question}

You have {n} quality-scored studies. Here is their data:
{studies_json}

Generate a comprehensive synthesis. Return JSON with exactly these keys:

1. "evidence_table": List of row objects, each with:
   - "author_year": "AuthorLastName et al. YEAR" or best available
   - "population": brief population description
   - "intervention": brief intervention
   - "comparison": comparator
   - "key_outcome": the main result
   - "effect_size": quantitative result if available, else "NR"
   - "quality_grade": A/B/C/D
   - "source": PubMed/SemanticScholar/ArXiv

2. "clinical_memo": String (3-5 paragraphs) covering:
   - Overall direction of evidence (consistent/mixed/insufficient)
   - Notable subgroup patterns
   - Key methodological limitations
   - Clinical recommendation strength

3. "unresolved_zones": List of strings — specific claims or questions that
   could NOT be verified or answered from these papers

4. "recommendation_grade": "A" | "B" | "C" | "I"
   (A=strong evidence, B=moderate, C=limited, I=insufficient)

5. "prisma_counts": Object with keys:
   - "identified": total papers retrieved
   - "screened": papers with abstracts
   - "included": papers passing quality threshold
   - "excluded": papers removed

Return ONLY the JSON object, no markdown."""


class SynthesizerAgent:
    """
    Agent 4: Synthesizes all findings into a PRISMA evidence table + clinical memo.
    """

    def __init__(self):
        self.anthropic_client = anthropic.Anthropic(
            api_key=os.getenv("ANTHROPIC_API_KEY", "")
        )
        self.model = "claude-sonnet-4-20250514"

    def run(
        self,
        papers: List[Dict],
        pico_question: str,
        total_retrieved: int,
        progress_callback=None,
    ) -> Dict:
        """
        Generate final synthesis from all scored papers.
        Returns the complete review output dict.
        """
        if progress_callback:
            progress_callback("📝 Agent 4: Synthesizing evidence and generating PRISMA table...")

        included = [p for p in papers if not p.get("excluded")]
        excluded = [p for p in papers if p.get("excluded")]

        if not included:
            return self._empty_synthesis(pico_question, total_retrieved, len(excluded))

        # Build compact studies summary for the prompt (avoid token overflow)
        studies_summary = []
        for p in included[:15]:  # Cap at 15 for prompt length
            pico = p.get("pico", {})
            quality = p.get("quality", {})
            studies_summary.append({
                "title": p.get("title", ""),
                "authors": p.get("authors", [])[:2],
                "year": p.get("year", ""),
                "source": p.get("source", ""),
                "population": pico.get("population"),
                "intervention": pico.get("intervention"),
                "comparison": pico.get("comparison"),
                "outcome": pico.get("outcome"),
                "study_design": pico.get("study_design"),
                "sample_size": pico.get("sample_size"),
                "evidence_grade": quality.get("evidence_grade", "D") if quality else "D",
                "overall_quality": quality.get("overall_quality", "low") if quality else "low",
            })

        try:
            synthesis = self._call_llm_synthesizer(
                pico_question, studies_summary, len(included), len(excluded), total_retrieved
            )
        except Exception as e:
            print(f"[SynthesizerAgent] LLM error: {e}")
            synthesis = self._rule_based_synthesis(
                included, excluded, pico_question, total_retrieved
            )

        # Attach raw papers to output for notebook analysis
        synthesis["papers_included"] = included
        synthesis["papers_excluded"] = excluded
        synthesis["pico_question"] = pico_question

        if progress_callback:
            progress_callback(
                f"✅ Agent 4: Synthesis complete! "
                f"Grade: {synthesis.get('recommendation_grade', '?')} | "
                f"{len(included)} studies included"
            )

        return synthesis

    def _call_llm_synthesizer(
        self,
        pico_question: str,
        studies: List[Dict],
        n_included: int,
        n_excluded: int,
        n_total: int,
    ) -> Dict:
        prompt = SYNTHESIS_PROMPT.format(
            pico_question=pico_question,
            n=n_included,
            studies_json=json.dumps(studies, indent=2)[:6000],
        )
        response = self.anthropic_client.messages.create(
            model=self.model,
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        raw = re.sub(r"```json|```", "", raw).strip()
        result = json.loads(raw)

        # Ensure prisma_counts are accurate
        result["prisma_counts"] = {
            "identified": n_total,
            "screened": n_total,
            "included": n_included,
            "excluded": n_excluded,
        }
        return result

    def _rule_based_synthesis(
        self,
        included: List[Dict],
        excluded: List[Dict],
        pico_question: str,
        total: int,
    ) -> Dict:
        """Minimal synthesis when LLM fails."""
        rows = []
        for p in included:
            pico = p.get("pico", {})
            quality = p.get("quality", {}) or {}
            authors = p.get("authors", ["Unknown"])
            rows.append({
                "author_year": f"{authors[0].split()[-1] if authors else 'Unknown'} et al. {p.get('year', '')}",
                "population": pico.get("population") or "See abstract",
                "intervention": pico.get("intervention") or "See abstract",
                "comparison": pico.get("comparison") or "See abstract",
                "key_outcome": pico.get("outcome") or "See abstract",
                "effect_size": "NR",
                "quality_grade": quality.get("evidence_grade", "D"),
                "source": p.get("source", ""),
            })
        return {
            "evidence_table": rows,
            "clinical_memo": (
                f"Automated synthesis of {len(included)} papers on: {pico_question}. "
                "Manual review recommended for full interpretation."
            ),
            "unresolved_zones": ["Full synthesis requires LLM — configure ANTHROPIC_API_KEY"],
            "recommendation_grade": "I",
            "prisma_counts": {
                "identified": total,
                "screened": total,
                "included": len(included),
                "excluded": len(excluded),
            },
        }

    def _empty_synthesis(self, question: str, total: int, excluded: int) -> Dict:
        return {
            "evidence_table": [],
            "clinical_memo": "No papers passed the quality threshold. Try broadening your search query.",
            "unresolved_zones": ["No included studies — widen search or lower confidence threshold"],
            "recommendation_grade": "I",
            "prisma_counts": {
                "identified": total,
                "screened": total,
                "included": 0,
                "excluded": excluded,
            },
            "pico_question": question,
            "papers_included": [],
            "papers_excluded": [],
        }
