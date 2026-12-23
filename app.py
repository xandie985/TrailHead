"""Entry point: `python app.py`, also used by the Hugging Face Space."""

import logging
import os

import uvicorn

# Read by Gradio on import: the app must not contact anyone when it runs offline.
os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")

from trailhead.ui.app import create_app

app = create_app()

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "7860")))
