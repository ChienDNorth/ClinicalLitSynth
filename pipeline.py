"""
pipeline.py — ClinicalLitSynth Core Orchestrator
Chains all 4 agents: Retrieve → Extract PICO → Score Quality → Synthesize
"""

import json
import os
import time
from datetime import datetime
from typing import Callable, Dict, Optional

from agents import (
    RetrieverAgent,
    PICOExtractorAgent,
    QualityScorerAgent,
    SynthesizerAgent,
)


class ClinicalLitSynthPipeline:
    """
    Main pipeline orchestrating the 4-agent systematic review workflow.

    Usage:
        pipeline = ClinicalLitSynthPipeline()
        result = pipeline.run(
            pico_question="In adults with T2DM, does SGLT2 inhibition reduce CV mortality?",
            progress_callback=print
        )
    """

    def __init__(self):
        self.retriever = RetrieverAgent()
        self.pico_extractor = PICOExtractorAgent()
        self.quality_scorer = QualityScorerAgent()
        self.synthesizer = SynthesizerAgent()

    def run(
        self,
        pico_question: str,
        progress_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict:
        """
        Execute the full pipeline end-to-end.

        Args:
            pico_question: Clinical question in PICO format
            progress_callback: Optional function to receive live status strings

        Returns:
            Complete synthesis dict with evidence table, memo, and raw paper data
        """
        start_time = time.time()

        def log(msg: str):
            if progress_callback:
                progress_callback(msg)
            print(f"[Pipeline] {msg}")

        log("=" * 60)
        log("🚀 ClinicalLitSynth Pipeline Starting")
        log(f"📋 Query: {pico_question}")
        log("=" * 60)

        # ── Agent 1: Retrieval ─────────────────────────────────────
        log("\n[STEP 1/4] Literature Retrieval")
        papers = self.retriever.run(pico_question, progress_callback=log)
        total_retrieved = len(papers)
        log(f"📚 Retrieved {total_retrieved} unique papers total")

        if not papers:
            log("⚠️  No papers found. Try rephrasing your PICO question.")
            return {"error": "No papers retrieved", "pico_question": pico_question}

        # ── Agent 2: PICO Extraction ───────────────────────────────
        log("\n[STEP 2/4] PICO Extraction")
        papers = self.pico_extractor.run(papers, progress_callback=log)
        log(f"🧬 PICO extracted from {len(papers)} papers")

        # ── Agent 3: Quality Scoring ───────────────────────────────
        log("\n[STEP 3/4] Quality Scoring (Cochrane RoB 2.0 + GRADE)")
        papers = self.quality_scorer.run(papers, progress_callback=log)
        grade_dist = QualityScorerAgent.grade_distribution(papers)
        log(f"📊 Grade distribution: {grade_dist}")

        # ── Agent 4: Synthesis ─────────────────────────────────────
        log("\n[STEP 4/4] Evidence Synthesis")
        result = self.synthesizer.run(
            papers,
            pico_question=pico_question,
            total_retrieved=total_retrieved,
            progress_callback=log,
        )

        # ── Metadata ───────────────────────────────────────────────
        elapsed = round(time.time() - start_time, 1)
        result["metadata"] = {
            "pico_question": pico_question,
            "run_timestamp": datetime.utcnow().isoformat() + "Z",
            "elapsed_seconds": elapsed,
            "grade_distribution": grade_dist,
            "total_retrieved": total_retrieved,
        }

        log("\n" + "=" * 60)
        log(f"✅ Pipeline complete in {elapsed}s")
        log(
            f"📄 Result: {len(result.get('evidence_table', []))} rows | "
            f"Grade: {result.get('recommendation_grade', '?')}"
        )
        log("=" * 60)

        # ── Save to outputs/ ───────────────────────────────────────
        self._save_output(result)

        return result

    def _save_output(self, result: Dict) -> str:
        """Persist the result JSON to outputs/ directory."""
        os.makedirs("outputs", exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        path = f"outputs/review_{ts}.json"
        # Don't serialize full paper objects to keep file readable
        slim = {k: v for k, v in result.items() if k not in ("papers_included", "papers_excluded")}
        with open(path, "w") as f:
            json.dump(slim, f, indent=2, default=str)
        print(f"[Pipeline] Output saved → {path}")
        return path


if __name__ == "__main__":
    # Quick CLI test
    pipeline = ClinicalLitSynthPipeline()
    result = pipeline.run(
        pico_question=(
            "In adults with Type 2 diabetes mellitus, does treatment with SGLT2 inhibitors "
            "reduce cardiovascular mortality compared to placebo or standard care?"
        ),
        progress_callback=print,
    )
    print("\n── EVIDENCE TABLE ──")
    for row in result.get("evidence_table", []):
        print(f"  {row.get('author_year')} | {row.get('quality_grade')} | {row.get('key_outcome')[:60]}")
    print(f"\n── RECOMMENDATION GRADE: {result.get('recommendation_grade')} ──")
