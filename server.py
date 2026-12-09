#!/usr/bin/env python3
"""
ENS160 の TVOC を受け取って Web ページに表示するサーバ (Flask)

フォルダ構成:
    server.py
    static/
        index.html   … ページの中身
        style.css    … 見た目
        app.js       … データを取ってきて表示する処理

起動:
    python3 server.py
ブラウザで:
    http://<このサーバのIP>:5000/

ラズパイからは POST /api/data に {"time": ..., "tvoc": ..., "validity": ...} を送る。
データはメモリ上に保持するだけなので、サーバを止めると消える。
"""
from collections import deque

from flask import Flask, jsonify, request

# static/ の中身を / 直下で配信する (例: static/style.css → /style.css)
app = Flask(__name__, static_folder="static", static_url_path="")

MAX_POINTS = 600  # 直近 600 件 (1 秒ごとなら約 10 分) を保持
data = deque(maxlen=MAX_POINTS)


@app.post("/api/data")
def receive():
    d = request.get_json(silent=True)
    if not d or "tvoc" not in d or "time" not in d:
        return jsonify(error="tvoc と time が必要です"), 400
    data.append({
        "time": float(d["time"]),
        "tvoc": int(d["tvoc"]),
        "validity": str(d.get("validity", "")),
    })
    return jsonify(ok=True)


@app.get("/api/data")
def history():
    return jsonify(list(data))


@app.get("/")
def index():
    return app.send_static_file("index.html")


if __name__ == "__main__":
    # 0.0.0.0 にすると同じネットワークの他の PC からも見られる
    app.run(host="0.0.0.0", port=5000)
