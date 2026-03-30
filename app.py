"""
app.py — ClinicalLitSynth Flask Web Application
Serves the UI and streams pipeline progress via Server-Sent Events (SSE).
"""

import json
import os
import queue
import threading
from flask import Flask, Response, jsonify, render_template, request, stream_with_context
from flask_cors import CORS
from dotenv import load_dotenv
from pipeline import ClinicalLitSynthPipeline

load_dotenv()

app = Flask(__name__)
CORS(app)

# Global results store (use Redis in production)
_results_store: dict = {}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/review", methods=["POST"])
def start_review():
    """
    POST /api/review
    Body: { "pico_question": "..." }
    Returns: { "job_id": "..." }
    """
    data = request.get_json()
    pico_question = (data or {}).get("pico_question", "").strip()

    if not pico_question:
        return jsonify({"error": "pico_question is required"}), 400
    if len(pico_question) < 20:
        return jsonify({"error": "Query too short — please provide a full PICO question"}), 400

    job_id = _generate_job_id()
    _results_store[job_id] = {"status": "running", "logs": [], "result": None}

    # Run pipeline in background thread
    thread = threading.Thread(
        target=_run_pipeline_thread,
        args=(job_id, pico_question),
        daemon=True,
    )
    thread.start()

    return jsonify({"job_id": job_id})


@app.route("/api/stream/<job_id>")
def stream_progress(job_id: str):
    """
    GET /api/stream/<job_id>
    Server-Sent Events stream of pipeline progress.
    """
    def event_generator():
        last_index = 0
        max_wait = 300  # 5 min timeout
        waited = 0

        while waited < max_wait:
            job = _results_store.get(job_id)
            if not job:
                yield _sse({"type": "error", "message": "Job not found"})
                return

            logs = job.get("logs", [])
            # Send any new logs
            for log in logs[last_index:]:
                yield _sse({"type": "log", "message": log})
            last_index = len(logs)

            if job["status"] == "done":
                yield _sse({"type": "done", "result": job["result"]})
                return
            elif job["status"] == "error":
                yield _sse({"type": "error", "message": job.get("error", "Unknown error")})
                return

            import time
            time.sleep(0.5)
            waited += 0.5

        yield _sse({"type": "error", "message": "Pipeline timeout"})

    return Response(
        stream_with_context(event_generator()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/api/result/<job_id>")
def get_result(job_id: str):
    """GET /api/result/<job_id> — fetch completed result."""
    job = _results_store.get(job_id)
    if not job:
        return jsonify({"error": "Not found"}), 404
    if job["status"] != "done":
        return jsonify({"status": job["status"]}), 202
    return jsonify(job["result"])


@app.route("/api/outputs")
def list_outputs():
    """List previously generated review JSONs."""
    output_dir = "outputs"
    if not os.path.exists(output_dir):
        return jsonify([])
    files = sorted(
        [f for f in os.listdir(output_dir) if f.endswith(".json")],
        reverse=True,
    )[:10]
    return jsonify(files)


# ── Helpers ────────────────────────────────────────────────────────


def _run_pipeline_thread(job_id: str, pico_question: str):
    """Background thread that runs the full pipeline."""
    def log_callback(msg: str):
        _results_store[job_id]["logs"].append(msg)

    try:
        pipeline = ClinicalLitSynthPipeline()
        result = pipeline.run(pico_question, progress_callback=log_callback)

        # Remove large raw paper lists before sending to frontend
        slim_result = {
            k: v for k, v in result.items()
            if k not in ("papers_included", "papers_excluded")
        }
        _results_store[job_id]["result"] = slim_result
        _results_store[job_id]["status"] = "done"
    except Exception as e:
        _results_store[job_id]["status"] = "error"
        _results_store[job_id]["error"] = str(e)
        print(f"[app] Pipeline error for job {job_id}: {e}")


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


def _generate_job_id() -> str:
    import uuid
    return str(uuid.uuid4())[:8]


if __name__ == "__main__":
    port = int(os.getenv("FLASK_PORT", 5001))
    debug = os.getenv("DEBUG", "true").lower() == "true"
    print(f"🧬 ClinicalLitSynth running at http://127.0.0.1:{port}/")
    app.run(host="0.0.0.0", port=port, debug=debug, threaded=True)
