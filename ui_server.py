from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request, send_from_directory

import config_runtime
import constants

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "ui" / "dist"
app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="")


@app.get("/api/health")
def health():
    return jsonify({"ok": True})


@app.get("/api/config")
def get_config():
    return jsonify(config_runtime.load_runtime_config())


@app.post("/api/config")
def save_config_route():
    payload = request.get_json(silent=True) or {}
    config = config_runtime.apply_runtime_config(payload)
    return jsonify(config)


@app.get("/api/resume")
def get_resume():
    return jsonify({"resumeText": config_runtime.read_resume_text()})


@app.post("/api/resume")
def save_resume_route():
    payload = request.get_json(silent=True) or {}
    resume_text = payload.get("resumeText", "")
    path = payload.get("path")
    saved_path = config_runtime.persist_resume_text(resume_text, path)
    return jsonify({"savedPath": saved_path, "resumeText": resume_text})


@app.post("/api/tune")
def tune_route():
    payload = request.get_json(silent=True) or {}
    resume_text = payload.get("resumeText", "") or config_runtime.read_resume_text()
    model = payload.get("model")
    try:
        result = config_runtime.tune_config_from_resume(resume_text, model=model)
        return jsonify({"ok": True, "config": result})
    except Exception as exc:  # pragma: no cover - defensive
        return jsonify({"ok": False, "error": str(exc)}), 500


@app.post("/api/run")
def run_pipeline_route():
    payload = request.get_json(silent=True) or {}
    config_runtime.apply_runtime_config(payload.get("config", {}))
    try:
        subprocess.run([sys.executable, "main.py"], cwd=str(ROOT), check=True)
    except subprocess.CalledProcessError as exc:
        return jsonify({"ok": False, "error": f"pipeline failed with {exc.returncode}"}), 500
    return jsonify({"ok": True})


@app.route("/")
def index():
    return send_from_directory(str(STATIC_DIR), "index.html")


@app.route("/<path:path>")
def static_files(path: str):
    return send_from_directory(str(STATIC_DIR), path)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
