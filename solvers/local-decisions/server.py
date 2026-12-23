"""A System One endpoint for a decision model on this machine's GPU, which scores each question as the model's own
evaluation scored it, with OneJev's training code, at the commit and with the patch the model's setup.sh installs.

    python server.py --onejev ~/mammoth/OneJev --model ~/mammoth/mammoth-1 --name baselabs/mammoth-1 --host 172.17.0.1

OneJev's own server serves images with an engine that mammoth-1's patch leaves as it is, so it would not apply the
block-bidirectional attention the model was trained with, and its patched engine applies it to text alone. So this
server scores a request as train.eval_mm scores evaluation rows. Each question is a row: the state, with each image as
<image:N>, and the images as its media, rendered by train.common.render_example in the frozen production rendering, and
scored by train.common.batch_scores, which scores training and evaluation, under the checkpoint's own readout from its
readout.json and config.json. An answer's probabilities are the softmax of its options' scores, at temperature 1.

POST /v1/systemone takes OneJev's request: model, state, choice questions, and media, each image {"type": "image",
"data": a base64 data URI}. GET /v1/models names the model. A request longer than the model's trained length is refused.
It runs one request at a time.
"""

import argparse
import base64
import io
import json
import sys
import tempfile
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

MAX_LENGTH = 16384  # the longest sequence the model was trained on, as its model card gives it


class Scorer:
    """The model, loaded as train.eval_mm loads it, and its answers to one request at a time."""

    def __init__(self, onejev: str, model: str, device: str):
        sys.path.insert(0, str(Path(onejev).expanduser()))  # OneJev's checkout, for its `train` package
        import torch
        from qev.calibrate import softmax
        from qev.prompt import render_question
        from qev.readout import HEAD_FILE, Readout, ReadoutConfig
        from train import common, mm

        self.torch, self.common, self.softmax, self.render_question = torch, common, softmax, render_question
        self.device = device
        self.media_root = Path(tempfile.mkdtemp(prefix="decisions-media-"))
        mm.set_root(self.media_root)
        model = str(Path(model).expanduser())
        self.bundle = common.load_bundle(model, device=device, dtype="bfloat16", multimodal=True)
        self.readout = ReadoutConfig.load(model)
        self.bundle.readout = Readout.attach(self.bundle.model, self.readout, slot_ids=self.bundle.slot_ids,
                                             head_path=Path(model) / HEAD_FILE if self.readout.head else None)

    def _save(self, media: list) -> list[dict]:
        """Each image saved as a file under the media root, as a training row refers to it: its path and its size."""
        from PIL import Image

        saved = []
        for item in media:
            if not isinstance(item, dict) or item.get("type") != "image" or not isinstance(item.get("data"), str):
                raise ValueError("each media item must be {type: image, data: a base64 data URI}")
            raw = base64.b64decode(item["data"].split(",", 1)[-1])
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
                name = f"{uuid.uuid4().hex}.png"
                image.convert("RGB").save(self.media_root / name)
            saved.append({"type": "image", "path": name, "h": height, "w": width})
        return saved

    def answer(self, body: dict) -> dict:
        torch, common = self.torch, self.common
        questions = body.get("questions") or {}
        if not questions or any(not isinstance(q, dict) or q.get("type") != "choice" for q in questions.values()):
            raise ValueError("a request needs one or more questions, and this server answers choice questions alone")
        media = self._save(body.get("media") or [])
        try:
            rows = []
            for qid, question in questions.items():
                labels = self.render_question("q", common.build_question(question)).labels
                # A target only lets the row render: the answer is the model's scores, not a comparison with it.
                rows.append({"id": qid, "state": body.get("state"), "question": question, "media": media, "target": {labels[0]: 1.0}})
            examples = [common.render_example(row, self.bundle.template_for(row), i, seed=None, augment=False) for i, row in enumerate(rows)]
            lengths = [self.bundle.prompt_length(example.prompt, row) for example, row in zip(examples, rows)]
            if max(lengths) > MAX_LENGTH:
                raise ValueError(f"a question of {max(lengths)} tokens is longer than the model's {MAX_LENGTH}")
            with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
                scores, _ = common.batch_scores(self.bundle, self.bundle.model, examples, rows, self.device)
            scores = scores.float().cpu().tolist()
        finally:
            for item in media:
                (self.media_root / item["path"]).unlink(missing_ok=True)
        answers = {}
        for row, example, row_scores in zip(rows, examples, scores):
            probabilities = self.softmax(row_scores[: len(example.labels)], 1.0)
            by_label = dict(zip(example.labels, probabilities))
            choice = max(by_label, key=by_label.get)
            answers[row["id"]] = {"type": "choice", "choice": choice, "probabilities": by_label, "confidence": by_label[choice]}
        return {"answers": answers, "usage": {"input_tokens": sum(lengths), "output_tokens": 0}}


def warm(scorer: Scorer) -> None:
    """Answer one request of two blank frames, so the first request of a game does not wait for kernels to load,
    which took 8.5 s."""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (384, 384)).save(buffer, "PNG")
    image = {"type": "image", "data": "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")}
    question = {"type": "choice", "instructions": "Which cell?", "criteria": {f"cell_{i}": None for i in range(100)}}
    scorer.answer({"state": {"earlier": "<image:1>", "screen": "<image:2>"}, "questions": {"q": question}, "media": [image, image]})


def serve(scorer: Scorer, name: str, host: str, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # so the solver keeps one connection open

        def _send(self, status: int, payload: dict) -> None:
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                self._send(200, {"models": [{"name": name, "description": "", "release_date": ""}]})
            elif self.path == "/health":
                self._send(200, {"status": "ok"})
            else:
                self._send(404, {"detail": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/systemone":
                self._send(404, {"detail": "not found"})
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                if body.get("model", name) != name:
                    self._send(404, {"detail": f"model {body.get('model')!r} is not served; this server serves {name}"})
                    return
                self._send(200, {"model": name, **scorer.answer(body)})
            except ValueError as e:
                self._send(422, {"detail": str(e)})

        def log_message(self, format: str, *args) -> None:
            pass

    print(f"serving {name} at http://{host}:{port}/v1/systemone", flush=True)
    HTTPServer((host, port), Handler).serve_forever()


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Serve a decision model on this machine's GPU as its evaluation scores it.")
    parser.add_argument("--onejev", required=True, help="OneJev's checkout, at the model's commit with its patch applied")
    parser.add_argument("--model", required=True, help="the model's downloaded folder")
    parser.add_argument("--name", required=True, help="the model's name, which requests must give, such as baselabs/mammoth-1")
    parser.add_argument("--host", default="127.0.0.1", help="127.0.0.1 if left out, or 172.17.0.1 for Harbor's containers")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--device", default="cuda:0")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = arguments()
    scorer = Scorer(args.onejev, args.model, args.device)
    warm(scorer)
    serve(scorer, args.name, args.host, args.port)
