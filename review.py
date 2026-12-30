# language: Python 3.11, file: review.py, target: Windows 11
# Post-game accuracy report: pulls the latest finished PGN from the public chess.com API and grades every move
# of BOTH sides with full-strength Stockfish; prints accuracy / avg loss / mistakes for me and the opponent.

import io
import json
import math
import time
import urllib.request
from pathlib import Path

import chess
import chess.pgn

import chess_bot

APP_DIR = Path(__file__).resolve().parent
STOCKFISH = APP_DIR / "stockfish.exe"
REVIEW_MOVETIME_MS = 200
MATE_CP = 10000


def _say(emit, msg: str) -> None:
    if emit is not None:
        emit(msg)
    else:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _get_json(url: str, timeout: float = 20.0):
    req = urllib.request.Request(url, headers={"User-Agent": "ChessBot-local/1.0 (personal autoplayer)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_last_game(username: str, session_started: float) -> dict | None:
    """Newest finished standard-chess game of `username` ended after the session started (60 s slack)."""
    u = username.strip().lower()
    if not u:
        return None
    for attempt in range(2):
        try:
            archives = _get_json(f"https://api.chess.com/pub/player/{u}/games/archives")["archives"]
        except Exception:
            time.sleep(8)
            continue
        for url in reversed(archives[-2:]):
            try:
                games = _get_json(url)["games"]
            except Exception:
                continue
            for g in reversed(games):
                if g.get("rules") != "chess":
                    continue
                end = g.get("end_time", 0)
                if end < session_started - 60:
                    continue
                white = g.get("white", {}).get("username", "").lower()
                black = g.get("black", {}).get("username", "").lower()
                if u not in (white, black) or not g.get("pgn"):
                    continue
                my_color = chess.WHITE if white == u else chess.BLACK
                side = "white" if my_color == chess.WHITE else "black"
                return {
                    "pgn": g["pgn"],
                    "my_color": my_color,
                    "white": white,
                    "black": black,
                    "time_class": g.get("time_class", ""),
                    "my_result": g.get(side, {}).get("result", ""),
                }
        if attempt == 0:
            time.sleep(8)
    return None


def _score_cp(kind: str, val: int) -> int:
    if kind == "mate":
        if val > 0:
            return MATE_CP - val * 100
        return -(MATE_CP + val * 100)
    return max(-MATE_CP, min(MATE_CP, val))


def _win_prob(cp: int) -> float:
    return 50.0 + 50.0 * (2.0 / (1.0 + math.exp(-0.00368208 * cp)) - 1.0)


def move_accuracy(cp_before: int, cp_after: int) -> float:
    delta = _win_prob(cp_before) - _win_prob(cp_after)
    acc = 103.1668 * math.exp(-0.04354 * delta) - 3.1669
    return max(0.0, min(100.0, acc))


def _new_side() -> dict:
    return {"acc_sum": 0.0, "n": 0, "loss_sum": 0, "counts": {"inaccuracy": 0, "mistake": 0, "blunder": 0}}


def analyze_game(pgn_text: str) -> dict | None:
    game = chess.pgn.read_game(io.StringIO(pgn_text))
    if game is None:
        return None
    moves = list(game.mainline_moves())
    if not moves:
        return None
    engine = chess_bot.Stockfish(str(STOCKFISH), skill=20, multipv=1)
    sides = {chess.WHITE: _new_side(), chess.BLACK: _new_side()}
    try:
        board = game.board()
        for move in moves:
            side = board.turn
            fen_before = board.fen()
            best_uci, kind, val = engine.evaluate(fen_before, REVIEW_MOVETIME_MS)
            if kind is None or val is None:
                board.push(move)
                continue
            cp_before = _score_cp(kind, val)
            board.push(move)
            _, kind2, val2 = engine.evaluate(board.fen(), REVIEW_MOVETIME_MS)
            if kind2 is None or val2 is None:
                continue
            cp_after = -_score_cp(kind2, val2)
            loss = max(0, cp_before - cp_after)
            s = sides[side]
            s["acc_sum"] += move_accuracy(cp_before, cp_after)
            s["n"] += 1
            s["loss_sum"] += loss
            if loss >= 50:
                tag = "blunder" if loss >= 300 else ("mistake" if loss >= 100 else "inaccuracy")
                s["counts"][tag] += 1
    finally:
        try:
            engine.proc.kill()
        except Exception:
            pass

    out = {"result": game.headers.get("Result", "")}
    for color, name in ((chess.WHITE, "white"), (chess.BLACK, "black")):
        s = sides[color]
        out[name] = {
            "n": s["n"],
            "accuracy": round(s["acc_sum"] / s["n"], 1) if s["n"] else 0.0,
            "avg_loss": round(s["loss_sum"] / s["n"]) if s["n"] else 0,
            "counts": s["counts"],
        }
    return out


def report_last_game(username: str, session_started: float, emit=None) -> dict | None:
    u = username.strip()
    if not u:
        _say(emit, "разбор: ник не указан — пропускаю")
        return None
    _say(emit, "разбор: ищу свежую партию в архиве chess.com…")
    found = fetch_last_game(u, session_started)
    if not found:
        _say(emit, "разбор: партия не появилась в публичном архиве — пропускаю")
        return None
    _say(emit, f"разбор: {found['white']} — {found['black']} ({found['time_class'] or 'chess'}), "
               f"считаю ходы обеих сторон, это ~20–40 секунд…")
    rep = analyze_game(found["pgn"])
    if not rep or (rep["white"]["n"] + rep["black"]["n"]) == 0:
        _say(emit, "разбор: не удалось разобрать партию")
        return None

    me_color = "white" if found["my_color"] == chess.WHITE else "black"
    opp_color = "black" if me_color == "white" else "white"
    result_word = {"win": "победа", "loss": "поражение", "draw": "ничья"}.get(found["my_result"], found["my_result"])

    for label, color in (("ТЫ", me_color), ("СОПЕРНИК", opp_color)):
        s = rep[color]
        name = found["white"] if color == "white" else found["black"]
        side_ru = "белые" if color == "white" else "чёрные"
        _say(emit, f"разбор: {label} — {name} ({side_ru}): accuracy {s['accuracy']}% | ходов {s['n']} | "
                   f"средняя потеря {s['avg_loss']} cp | неточностей {s['counts']['inaccuracy']}, "
                   f"ошибок {s['counts']['mistake']}, зевков {s['counts']['blunder']}")
    _say(emit, f"разбор: итог — {result_word} ({rep['result']})")

    return {
        "me": me_color,
        "opponent": opp_color,
        "my_accuracy": rep[me_color]["accuracy"],
        "opponent_accuracy": rep[opp_color]["accuracy"],
        "white": rep["white"],
        "black": rep["black"],
        "result": rep["result"],
    }
