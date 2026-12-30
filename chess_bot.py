# language: Python 3.11, file: chess_bot.py, target: Windows 11, Playwright + python-chess + Stockfish 19
# chess.com auto-player: DOM board -> constrained Stockfish -> humanized click/drag.
# Fair Play on chess.com is statistical: instant engine moves get flagged; delays + skill downgrade are built in.

import argparse
import asyncio
import random
import re
import subprocess
import threading
import time
from pathlib import Path

import chess
from playwright.async_api import async_playwright, Page

BOARD_JS = r"""
() => {
  const board = document.querySelector('wc-chess-board') || document.querySelector('chess-board') || document.querySelector('.board');
  if (!board) return null;
  const rect = board.getBoundingClientRect();
  if (rect.width < 100 || rect.height < 100) return null;

  const pieceEls = [];
  const seen = new Set();
  const push = (list) => { for (const el of list) if (!seen.has(el)) { seen.add(el); pieceEls.push(el); } };
  push(document.querySelectorAll('.piece'));
  if (board.shadowRoot) push(board.shadowRoot.querySelectorAll('.piece'));
  if (!pieceEls.length) return null;

  const KIND_WORDS = [['pawn','p'],['knight','n'],['bishop','b'],['rook','r'],['queen','q'],['king','k'],
                      ['пешк','p'],['кон','n'],['слон','b'],['ладь','r'],['ферз','q'],['корол','k']];
  const UNICODE = {'♙':'p','♘':'n','♗':'b','♖':'r','♕':'q','♔':'k','♟':'p','♞':'n','♝':'b','♜':'r','♛':'q','♚':'k'};

  function classify(el) {
    const chunks = [
      el.getAttribute('class') || '',
      el.getAttribute('data-piece') || '',
      el.getAttribute('style') || '',
      el.getAttribute('aria-label') || ''
    ].join(' ').toLowerCase();
    let m = chunks.match(/(?:^|[^a-z0-9])([wb])([pnbrqk])(?:[^a-z0-9]|$)/);
    if (m) return { c: m[1], k: m[2] };
    const color = /white|бел/.test(chunks) ? 'w' : (/black|чёрн|черн/.test(chunks) ? 'b' : null);
    let kind = null;
    for (const [word, letter] of KIND_WORDS) if (chunks.includes(word)) { kind = letter; break; }
    if (color && kind) return { c: color, k: kind };
    for (const ch of (el.textContent || '')) {
      if (UNICODE[ch]) return { c: '♙♘♗♖♕♔'.includes(ch) ? 'w' : 'b', k: UNICODE[ch] };
    }
    return null;
  }

  const flipped = board.classList.contains('flipped') || !!board.closest('.flipped');
  const cw = rect.width / 8, ch = rect.height / 8;
  const pieces = {};
  for (const el of pieceEls) {
    const r = el.getBoundingClientRect();
    if (r.width < 5 || r.height < 5) continue;
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cx < rect.left || cx > rect.right || cy < rect.top || cy > rect.bottom) continue;
    const col = Math.max(0, Math.min(7, Math.floor((cx - rect.left) / cw)));
    const row = Math.max(0, Math.min(7, Math.floor((cy - rect.top) / ch)));
    const file = flipped ? 7 - col : col;
    const rank = flipped ? row + 1 : 8 - row;
    const t = classify(el);
    if (!t) continue;
    pieces['abcdefgh'[file] + rank] = t.c === 'w' ? t.k.toUpperCase() : t.k;
  }
  if (!Object.keys(pieces).length) return null;

  const bottomClock = document.querySelector('.clock-bottom');
  let ourTurn = null;
  let ourWhite = null;
  if (bottomClock) {
    const bc = bottomClock.getAttribute('class') || '';
    ourTurn = /player-turn/.test(bc);
    if (/(^|\s)clock-white(\s|$)/.test(bc)) ourWhite = true;
    else if (/(^|\s)clock-black(\s|$)/.test(bc)) ourWhite = false;
  }
  const vis = (e) => {
    const r = e.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    const cs = getComputedStyle(e);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity || '1') > 0
      && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
  };
  const gameOver = [...document.querySelectorAll(
    '.game-over-modal-shell-content, .game-over-modal-content, .modal-game-over, [data-cy="game-over-modal"]'
  )].some(vis);

  // экран выбора бота / лобби: партия ещё не начата (CTA «Играть» / «Начать партию» на правой панели)
  let lobby = false;
  for (const b of document.querySelectorAll('button.bot-selection-cta-button-button, button[class*="bot-selection-cta"]')) {
    if (vis(b)) { lobby = true; break; }
  }
  if (!lobby) {
    for (const b of document.querySelectorAll('button')) {
      if (!vis(b)) continue;
      const br = b.getBoundingClientRect();
      if (br.left < innerWidth * 0.5) continue;
      if (/^(начать партию|начать игру|найти игру)$/i.test((b.innerText || '').trim())) { lobby = true; break; }
    }
  }
  return { flipped, pieces, ourTurn, ourWhite, gameOver, lobby, rect: { x: rect.left, y: rect.top, w: rect.width, h: rect.height } };
}
"""

NEW_GAME_JS = r"""
() => {
  const vis = (e) => {
    const r = e.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    const cs = getComputedStyle(e);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
  };
  const modal = [...document.querySelectorAll('.game-over-modal-shell-content, .game-over-modal-content, .modal-game-over, [data-cy="game-over-modal"]')].find(vis);
  if (!modal) return null;
  const els = [...modal.querySelectorAll('button, a, [role=button]')].filter(vis);
  const exact = /^(новая партия|новая игра|играть снова|сыграть ещё раз|сыграть еще раз|реванш|new game|play again|rematch)$/i;
  const loose = /(парти|игр|реванш|game|play|rematch)/i;
  const bad = /(разбор|анализ|реклам|review|analysis|ad\b|share|подел|скачать|download)/i;
  for (const re of [exact, loose]) {
    for (const e of els) {
      const t = ((e.innerText || '').trim().replace(/\s+/g, ' ') || (e.getAttribute('aria-label') || '').trim());
      if (!t || bad.test(t)) continue;
      if (re.test(t)) {
        const r = e.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2, t: t.slice(0, 40) };
      }
    }
  }
  return null;
}
"""

CTA_JS = r"""
() => {
  const vis = (e) => {
    const r = e.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    const cs = getComputedStyle(e);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.right > 0 && r.bottom > 0 && r.left < innerWidth && r.top < innerHeight;
  };
  for (const e of document.querySelectorAll('button.bot-selection-cta-button-button, button[class*="bot-selection-cta"]')) {
    if (!vis(e)) continue;
    const r = e.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2, t: (e.innerText || '').trim() || 'Играть' };
  }
  const re = /^(играть|начать партию|начать игру|найти игру|новая партия|играть снова|play|new game|start game)$/i;
  for (const e of document.querySelectorAll('button, a, [role=button]')) {
    if (!vis(e)) continue;
    const r = e.getBoundingClientRect();
    if (r.left < innerWidth * 0.5) continue;
    const t = (e.innerText || '').trim().replace(/\s+/g, ' ');
    const cls = String(e.className || '');
    if (re.test(t) && /(primary|cta|bot-selection|play|start)/i.test(cls)) {
      return { x: r.left + r.width / 2, y: r.top + r.height / 2, t: t.slice(0, 40) };
    }
  }
  return null;
}
"""


PROMO_JS = r"""
() => {
  const hosts = [...document.querySelectorAll('wc-promotion, .promotion-window, .promotion-menu, [class*="promotion"]')];
  for (const host of hosts) {
    const el = host.querySelector('.wq, .bq, [data-piece="wq"], [data-piece="bq"], [data-piece="WQ"], [data-piece="BQ"], [data-piece="q"], [data-piece="Q"], .piece.queen, [aria-label*="ueen"], [aria-label*="ерз"]');
    if (el) {
      const r = el.getBoundingClientRect();
      if (r.width > 4) return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    }
  }
  return null;
}
"""


def placement_from_pieces(pieces: dict[str, str]) -> str | None:
    board = chess.Board(None)
    try:
        for sq, sym in pieces.items():
            board.set_piece_at(chess.parse_square(sq), chess.Piece.from_symbol(sym))
    except (ValueError, KeyError):
        return None
    return board.board_fen()


def guess_castling(board: chess.Board) -> str:
    rights = []
    wk = board.piece_at(chess.E1)
    if wk and wk.piece_type == chess.KING and wk.color == chess.WHITE:
        if board.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE) \
                and not board.piece_at(chess.F1) and not board.piece_at(chess.G1):
            rights.append("K")
        if board.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE) \
                and not board.piece_at(chess.B1) and not board.piece_at(chess.C1) and not board.piece_at(chess.D1):
            rights.append("Q")
    bk = board.piece_at(chess.E8)
    if bk and bk.piece_type == chess.KING and bk.color == chess.BLACK:
        if board.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK) \
                and not board.piece_at(chess.F8) and not board.piece_at(chess.G8):
            rights.append("k")
        if board.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK) \
                and not board.piece_at(chess.B8) and not board.piece_at(chess.C8) and not board.piece_at(chess.D8):
            rights.append("q")
    return "".join(rights) or "-"


def square_center(rect: dict, sq: str, flipped: bool) -> tuple[float, float]:
    file = ord(sq[0]) - ord("a")
    rank = int(sq[1]) - 1
    col = 7 - file if flipped else file
    row = rank if flipped else 7 - rank
    return (rect["x"] + (col + 0.5) * rect["w"] / 8,
            rect["y"] + (row + 0.5) * rect["h"] / 8)


class Stockfish:
    def __init__(self, path: str, skill: int, multipv: int = 4):
        self.path = str(Path(path).resolve())
        self.skill = int(skill)
        self.multipv = int(multipv)
        self.proc = None
        self._lock = threading.RLock()
        self._spawn()

    def _spawn(self) -> None:
        self.proc = subprocess.Popen(
            [self.path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1, cwd=str(Path(self.path).parent),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._cmd("uci")
        self._wait("uciok")
        self._cmd("setoption name Threads value 1")
        self._cmd("setoption name Hash value 64")
        self._cmd(f"setoption name Skill Level value {self.skill}")
        self._cmd(f"setoption name MultiPV value {self.multipv}")
        self._cmd("ucinewgame")
        self._cmd("isready")
        self._wait("readyok")

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def restart(self) -> None:
        with self._lock:
            try:
                if self.proc is not None and self.proc.poll() is None:
                    self.proc.kill()
            except Exception:
                pass
            self._spawn()

    def _cmd(self, s: str) -> None:
        if not self.alive():
            raise RuntimeError("Stockfish не запущен")
        try:
            self.proc.stdin.write(s + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as e:
            raise RuntimeError(f"Stockfish недоступен: {e}") from e

    def _readline(self) -> str:
        if self.proc is None or self.proc.stdout is None:
            raise RuntimeError("Stockfish не запущен")
        line = self.proc.stdout.readline()
        if line == "":
            # раньше цикл `if not line: continue` навсегда зависал на мёртвом процессе —
            # именно из-за этого бот «переставал работать сам по себе» (нужен был STOP/START)
            raise RuntimeError("Stockfish завершился (некорректная позиция или сбой)")
        return line

    def set_skill(self, skill: int) -> None:
        with self._lock:
            self.skill = int(skill)
            if not self.alive():
                self.restart()
                return
            self._cmd(f"setoption name Skill Level value {self.skill}")

    def _evaluate_once(self, fen: str, movetime_ms: int) -> tuple[str | None, str | None, int | None]:
        self._cmd(f"position fen {fen}")
        self._cmd(f"go movetime {movetime_ms}")
        best: str | None = None
        kind: str | None = None
        val: int | None = None
        while True:
            line = self._readline().strip()
            if not line:
                continue
            if line.startswith("info ") and " pv " in line and " score " in line:
                if " multipv " not in line or " multipv 1 " in line:
                    sc = re.search(r" score (cp|mate) (-?\d+)", line)
                    if sc:
                        kind, val = sc.group(1), int(sc.group(2))
            elif line.startswith("bestmove"):
                parts = line.split()
                best = parts[1] if len(parts) > 1 and parts[1] != "(none)" else None
                break
        return best, kind, val

    def evaluate(self, fen: str, movetime_ms: int) -> tuple[str | None, str | None, int | None]:
        with self._lock:
            try:
                return self._evaluate_once(fen, movetime_ms)
            except (RuntimeError, OSError):
                self.restart()
                return self._evaluate_once(fen, movetime_ms)

    def _wait(self, token: str) -> None:
        while True:
            line = self._readline()
            if line.strip() == token:
                return

    def _choose_once(self, fen: str, movetime_ms: int, weak_chance: float, max_loss_cp: int) -> str | None:
        self._cmd(f"position fen {fen}")
        self._cmd(f"go movetime {movetime_ms}")
        candidates: dict[int, tuple[str, str, int]] = {}
        best: str | None = None
        while True:
            line = self._readline().strip()
            if not line:
                continue
            if line.startswith("info ") and " multipv " in line and " pv " in line:
                mp = re.search(r" multipv (\d+)", line)
                pv = re.search(r" pv (\S+)", line)
                sc = re.search(r" score (cp|mate) (-?\d+)", line)
                if mp and pv and sc:
                    candidates[int(mp.group(1))] = (pv.group(1), sc.group(1), int(sc.group(2)))
            elif line.startswith("bestmove"):
                parts = line.split()
                best = parts[1] if len(parts) > 1 and parts[1] != "(none)" else None
                break
        if best is None:
            return None
        if random.random() < weak_chance and 1 in candidates:
            _, bkind, bval = candidates[1]
            if bkind == "cp":
                alts = []
                for k, (mv, kind, val) in candidates.items():
                    if k == 1 or kind != "cp" or mv == best:
                        continue
                    loss = bval - val
                    if 0 <= loss <= max_loss_cp:
                        alts.append((mv, loss))
                if alts:
                    weights = [1.0 / (1.0 + loss) for _, loss in alts]
                    best = random.choices([m for m, _ in alts], weights=weights)[0]
        return best

    def choose(self, fen: str, movetime_ms: int, weak_chance: float, max_loss_cp: int) -> str | None:
        with self._lock:
            try:
                return self._choose_once(fen, movetime_ms, weak_chance, max_loss_cp)
            except (RuntimeError, OSError):
                # движок мог упасть на битой позиции — перезапускаем и пробуем ещё раз,
                # чтобы партия не вставала насмерть
                self.restart()
                return self._choose_once(fen, movetime_ms, weak_chance, max_loss_cp)


async def read_state(page: Page) -> dict | None:
    try:
        return await page.evaluate(BOARD_JS)
    except Exception:
        return None


async def click_promotion(page: Page) -> None:
    try:
        hit = await page.evaluate(PROMO_JS)
        if hit:
            await page.mouse.click(hit["x"], hit["y"])
    except Exception:
        pass


def _say(emit, msg: str) -> None:
    if emit is not None:
        emit(msg)
    else:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


async def sleep_interruptible(seconds: float, stop=None) -> bool:
    t0 = time.monotonic()
    while True:
        if stop is not None and stop.is_set():
            return False
        left = seconds - (time.monotonic() - t0)
        if left <= 0:
            return True
        await asyncio.sleep(min(0.1, left))


def board_from_pieces(pieces: dict[str, str]) -> chess.Board:
    board = chess.Board(None)
    for sq, sym in pieces.items():
        board.set_piece_at(chess.parse_square(sq), chess.Piece.from_symbol(sym))
    return board


def both_kings_present(pieces: dict[str, str]) -> bool:
    try:
        board = board_from_pieces(pieces)
    except (ValueError, KeyError):
        return False
    # ровно по одному королю каждого цвета: при анимации DOM иногда дублирует/теряет фигуру,
    # а Stockfish на позиции без короля или с тремя королями сразу падает
    return (len(board.pieces(chess.KING, chess.WHITE)) == 1
            and len(board.pieces(chess.KING, chess.BLACK)) == 1)


async def read_settled(page: Page, stop=None, interval: float = 0.15) -> dict | None:
    """Read the board until two consecutive valid snapshots match (animation finished).

    chess.com animates a move for ~150-350 ms and toggles the clock/turn as soon as the move
    arrives. During the animation (and while the checked king is re-rendered) a single read can
    catch a flying piece or a temporarily missing king: the FEN built from it is illegal or
    misses the check, the site rejects the click, and Stockfish may exit on a kingless FEN.
    So we require both kings on the board and two identical snapshots in a row.
    """
    prev = None
    while True:
        if stop is not None and stop.is_set():
            return None
        cur = await read_state(page)
        if not cur:
            return None
        if not both_kings_present(cur["pieces"]):
            prev = None
        elif prev is not None and (
            cur["pieces"] == prev["pieces"] and cur["flipped"] == prev["flipped"]
            and cur.get("ourTurn") == prev.get("ourTurn")
            and cur.get("ourWhite") == prev.get("ourWhite")
            and cur.get("gameOver") == prev.get("gameOver")
        ):
            return cur
        else:
            prev = cur
        await asyncio.sleep(interval)


async def wait_for_change(page: Page, before: str, timeout: float = 3.0, stop=None) -> dict | None:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if stop is not None and stop.is_set():
            return None
        st = await read_settled(page, stop)
        if stop is not None and stop.is_set():
            return None
        if st and placement_from_pieces(st["pieces"]) != before:
            return st
    return None


async def make_move(page: Page, cfg: argparse.Namespace, engine: "Stockfish", stop, emit,
                    last_handled: str | None) -> tuple[str | None, str]:
    """Try up to 3 times to play a legal move from the current settled position.

    Each attempt re-reads the settled board and rebuilds the FEN; right before clicking it
    re-checks that the position is still the same. Returns (expected placement after our move,
    status) with status 'moved' | 'idle' | 'failed' | 'stopped'.
    """
    for attempt in range(3):
        if stop is not None and stop.is_set():
            return None, "stopped"
        cur = await read_settled(page, stop)
        if stop is not None and stop.is_set():
            return None, "stopped"
        if not cur or cur.get("gameOver"):
            return None, "idle"
        placement = placement_from_pieces(cur["pieces"])
        if not placement:
            return None, "idle"
        our_white = cur.get("ourWhite")
        if our_white is None:
            our_white = not cur["flipped"]
        our_turn = cur.get("ourTurn")
        if our_turn is None:
            our_turn = placement != last_handled
        if not our_turn or placement == last_handled:
            # not our turn, or position after our own move while the clock hasn't flipped yet
            return None, "idle"

        board = board_from_pieces(cur["pieces"])
        our_color = chess.WHITE if our_white else chess.BLACK
        opp_color = not our_color
        # never send an inconsistent snapshot to Stockfish: a missing king makes it exit
        # ("Unsupported position. Incorrect number of kings"), and an opponent king in check
        # while it is our turn means the board was read mid-animation -> rebuild on next attempt
        if board.king(our_color) is None or board.king(opp_color) is None:
            continue
        if board.is_attacked_by(our_color, board.king(opp_color)):
            continue
        turn_ch = "w" if our_white else "b"
        castling = guess_castling(board) if attempt == 0 else "-"
        fen = f"{board.board_fen()} {turn_ch} {castling} - 0 1"
        try:
            legal = chess.Board(fen)
        except ValueError:
            continue
        if not any(legal.legal_moves):
            return None, "idle"
        move = engine.choose(fen, cfg.movetime, cfg.weak if attempt == 0 else 0.0, cfg.max_loss)
        if not move:
            continue
        try:
            m = chess.Move.from_uci(move)
        except ValueError:
            continue
        if m not in legal.legal_moves:
            continue
        expected = legal.copy()
        expected.push(m)
        expected_placement = expected.board_fen()

        human_delay = random.uniform(cfg.min_delay, cfg.max_delay)
        if not await sleep_interruptible(human_delay, stop):
            return None, "stopped"

        # Re-check the board right before clicking: the FEN and click coordinates must be fresh.
        fresh = await read_settled(page, stop)
        if stop is not None and stop.is_set():
            return None, "stopped"
        if not fresh or fresh.get("gameOver"):
            return None, "idle"
        if placement_from_pieces(fresh["pieces"]) != placement:
            # position changed while we were thinking (opponent move / animation): re-decide
            return None, "idle"
        fresh_white = fresh.get("ourWhite")
        if fresh_white is not None and fresh_white != our_white:
            return None, "idle"
        if fresh.get("ourTurn") is False:
            return None, "idle"

        if attempt > 0:
            # clear any leftover selection from a rejected click
            rect = fresh["rect"]
            await page.mouse.click(max(2.0, rect["x"] - 16.0), rect["y"] + 16.0)
            await asyncio.sleep(0.05)

        x1, y1 = square_center(fresh["rect"], move[:2], fresh["flipped"])
        x2, y2 = square_center(fresh["rect"], move[2:4], fresh["flipped"])
        await page.mouse.click(x1, y1)
        await asyncio.sleep(random.uniform(0.07, 0.2))
        await page.mouse.click(x2, y2)
        if len(move) == 5:
            await asyncio.sleep(0.35)
            await click_promotion(page)

        changed = await wait_for_change(page, placement, timeout=3.0, stop=stop)
        if stop is not None and stop.is_set():
            return None, "stopped"
        if changed:
            _say(emit, f"ход {move}")
            # expected placement (after our move) is the marker: if the clock lags, the same board
            # with ourTurn=true is skipped instead of making a second move in a row (premove)
            return expected_placement, "moved"
        # board settled at the same placement: click was rejected (e.g. guessed castling was
        # illegal, or the site was busy) -> next attempt rebuilds FEN fresh, without castling rights
    return None, "failed"


PICK_PAGE_JS = r"""
() => {
  const board = document.querySelector('wc-chess-board, chess-board');
  if (!board) return null;
  const r = board.getBoundingClientRect();
  if (r.width < 100 || r.height < 100) return null;
  const vis = (e) => {
    const q = e.getBoundingClientRect();
    if (q.width < 4 || q.height < 4) return false;
    const cs = getComputedStyle(e);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && q.right > 0 && q.bottom > 0 && q.left < innerWidth && q.top < innerHeight;
  };
  const gameOver = [...document.querySelectorAll('.game-over-modal-shell-content, .game-over-modal-content, .modal-game-over')].some(vis);
  let lobby = false;
  for (const b of document.querySelectorAll('button.bot-selection-cta-button-button, button[class*="bot-selection-cta"]')) {
    if (vis(b)) { lobby = true; break; }
  }
  if (!lobby) {
    for (const b of document.querySelectorAll('button')) {
      if (!vis(b)) continue;
      const br = b.getBoundingClientRect();
      if (br.left < innerWidth * 0.5) continue;
      if (/^(начать партию|начать игру|найти игру)$/i.test((b.innerText || '').trim())) { lobby = true; break; }
    }
  }
  return {
    active: !gameOver && !lobby,
    visible: document.visibilityState === 'visible',
    inGameUrl: /\/game\//.test(location.pathname),
    path: location.pathname,
  };
}
"""


async def acquire_page(pw, cfg: argparse.Namespace):
    if cfg.cdp:
        browser = await pw.chromium.connect_over_cdp(cfg.cdp)
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        pages = [p for p in ctx.pages if "chess.com" in (p.url or "")]
        best = None
        best_score = -1
        for p in pages:
            try:
                info = await p.evaluate(PICK_PAGE_JS)
            except Exception:
                continue
            if not info:
                continue
            score = (4 if info.get("visible") else 0) + (2 if info.get("active") else 0) + (1 if info.get("inGameUrl") else 0)
            if score > best_score:
                best_score, best = score, p
        if best is not None:
            return best, browser
        for p in pages:
            if "/play" in (p.url or "") and "/analysis" not in (p.url or ""):
                return p, browser
        if pages:
            return pages[0], browser
        page = await ctx.new_page()
        await page.goto(cfg.url, wait_until="domcontentloaded")
        return page, browser
    ctx = await pw.chromium.launch_persistent_context(
        user_data_dir=cfg.profile,
        headless=False,
        viewport=None,
        args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
        ignore_default_args=["--enable-automation"],
    )
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    await page.goto(cfg.url, wait_until="domcontentloaded")
    return page, ctx


def _event(cfg: argparse.Namespace, kind: str, **data) -> None:
    cb = getattr(cfg, "on_event", None)
    if cb is not None:
        try:
            cb(kind, data)
        except Exception:
            pass


async def _click_at(page: Page, js: str) -> dict | None:
    try:
        hit = await page.evaluate(js)
    except Exception:
        return None
    if not hit:
        return None
    try:
        await page.mouse.click(hit["x"], hit["y"])
    except Exception:
        return None
    return hit


async def wait_active_game(page: Page, timeout: float = 10.0, stop=None) -> bool:
    """True as soon as the board is in a live game: no game-over modal, no bot-selection lobby."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if stop is not None and stop.is_set():
            return False
        st = await read_state(page)
        if st and not st.get("gameOver") and not st.get("lobby"):
            return True
        await asyncio.sleep(0.35)
    return False


async def start_next_game(page: Page, cfg: argparse.Namespace, stop=None, emit=None) -> bool:
    """Finish the auto-series flow on the chess.com UI: close the game-over modal, press Play, wait for the game."""
    hit = await _click_at(page, NEW_GAME_JS)
    if hit:
        _say(emit, f"серия: нажал «{hit.get('t', 'новая партия')}»")
        await asyncio.sleep(1.0)
        if await wait_active_game(page, timeout=1.5, stop=stop):
            return True

    for attempt in range(3):
        if stop is not None and stop.is_set():
            return False
        hit = await _click_at(page, CTA_JS)
        if hit:
            _say(emit, f"серия: нажал «{hit.get('t', 'Играть')}» — стартую новую партию")
            if await wait_active_game(page, timeout=10.0, stop=stop):
                await asyncio.sleep(0.6)
                return True
        # модалка могла остаться/появиться снова, либо кнопка не сработала
        again = await _click_at(page, NEW_GAME_JS)
        if again:
            await asyncio.sleep(0.8)
        if attempt == 1:
            try:
                is_comp = "/computer" in (page.url or "")
                target = "https://www.chess.com/play/computer" if is_comp else cfg.url
                _say(emit, f"серия: перезагружаю страницу ({target})…")
                await page.goto(target, wait_until="domcontentloaded")
                await asyncio.sleep(2.5)
                hit = await _click_at(page, CTA_JS)
                if hit and await wait_active_game(page, timeout=10.0, stop=stop):
                    await asyncio.sleep(0.6)
                    return True
            except Exception as e:
                _say(emit, f"серия: перезагрузка не помогла ({type(e).__name__}: {e})")
    return await wait_active_game(page, timeout=2.0, stop=stop)


async def play(cfg: argparse.Namespace, engine: Stockfish, stop=None, emit=None) -> str:
    """Main loop. Returns the reason it ended: 'stopped' | 'series_done' | 'page_closed'."""
    auto_next = bool(getattr(cfg, "auto_next", False))
    games_limit = max(0, int(getattr(cfg, "games_limit", 0) or 0))  # 0 = бесконечно
    lim_txt = str(games_limit) if games_limit else "∞"

    async with async_playwright() as pw:
        page, _owner = await acquire_page(pw, cfg)
        _say(emit, f"подключено к браузеру: {page.url}")
        if auto_next:
            _say(emit, f"режим БЕЗ ОСТАНОВКИ: партий — {lim_txt}, дальше сам остановлюсь")
            _event(cfg, "series", done=0, limit=games_limit)
        else:
            _say(emit, "открой live-партию; бот ходит, когда твоя очередь")

        last_handled: str | None = None
        game_over_seen = False
        active_game = False
        games_done = 0
        session_started = time.time()
        fail_logged_for: str | None = None
        read_fail_streak = 0
        lobby_hint_logged = False

        while True:
            if stop is not None and stop.is_set():
                _say(emit, "остановлен")
                return "stopped"
            await asyncio.sleep(0.15)
            state = await read_settled(page, stop)
            if stop is not None and stop.is_set():
                _say(emit, "остановлен")
                return "stopped"
            if not state:
                if page.is_closed():
                    _say(emit, "вкладка с шахматами закрыта — переподключаюсь…")
                    return "page_closed"
                read_fail_streak += 1
                if read_fail_streak >= 40:
                    # доска пропала на ~6+ секунд (перезагрузка вкладки, ушли со страницы) — переподключаемся
                    _say(emit, "доска пропала из виду — переподключаюсь…")
                    return "page_closed"
                continue
            read_fail_streak = 0
            placement = placement_from_pieces(state["pieces"])
            if not placement:
                continue

            # ---- 1. партия окончена (модалка game over) ----
            if state.get("gameOver"):
                last_handled = None
                if not game_over_seen:
                    game_over_seen = True
                    was_active = active_game
                    active_game = False
                    if was_active:
                        games_done += 1
                        _event(cfg, "series", done=games_done, limit=games_limit)
                        in_series = f" · в серии {games_done}{'/' + str(games_limit) if games_limit else ''}"
                        is_computer = "/computer" in (page.url or "")
                        if is_computer:
                            _say(emit, f"партия окончена{in_series} — у ботов архив закрытый, разбор пропускаю")
                        elif getattr(cfg, "username", ""):
                            _say(emit, f"партия окончена{in_series}")
                            try:
                                import review as review_mod
                                await asyncio.to_thread(review_mod.report_last_game, cfg.username, session_started, emit)
                            except Exception as e:
                                _say(emit, f"разбор упал: {type(e).__name__}: {e}")
                        else:
                            _say(emit, f"партия окончена{in_series}")
                        session_started = time.time()
                    else:
                        _say(emit, "на доске уже висит оконченная партия")

                    if auto_next:
                        if was_active and games_limit and games_done >= games_limit:
                            _say(emit, f"серия завершена — сыграно партий: {games_done}")
                            _event(cfg, "series_done", done=games_done, limit=games_limit)
                            return "series_done"
                        _say(emit, "серия: запускаю следующую партию…")
                        try:
                            ok = await start_next_game(page, cfg, stop, emit)
                        except Exception as e:
                            ok = False
                            _say(emit, f"серия: ошибка запуска новой партии: {type(e).__name__}: {e}")
                        if ok:
                            last_handled = None
                            game_over_seen = False
                            fail_logged_for = None
                            lobby_hint_logged = False
                            continue
                        _say(emit, "серия: не смог запустить партию сам — жду, пока начнёшь вручную")
                    else:
                        _say(emit, "жду следующую партию (включи БЕЗ ОСТАНОВКИ, чтобы бот стартовал сам)")
                await asyncio.sleep(0.8)
                continue
            game_over_seen = False

            # ---- 2. экран выбора бота / лобби: партия ещё не начата ----
            if state.get("lobby"):
                active_game = False
                last_handled = None
                if auto_next:
                    _say(emit, "серия: стартую партию…")
                    try:
                        ok = await start_next_game(page, cfg, stop, emit)
                    except Exception as e:
                        ok = False
                        _say(emit, f"серия: ошибка старта: {type(e).__name__}: {e}")
                    if not ok:
                        await asyncio.sleep(1.5)
                else:
                    if not lobby_hint_logged:
                        lobby_hint_logged = True
                        _say(emit, "экран выбора партии: выбери бота и нажми «Играть» (или включи БЕЗ ОСТАНОВКИ — нажму сам)")
                    await asyncio.sleep(0.4)
                continue
            lobby_hint_logged = False

            # ---- 3. идёт партия: наш ход? ----
            active_game = True
            our_white = state.get("ourWhite")
            if our_white is None:
                our_white = not state["flipped"]
            our_turn = state.get("ourTurn")
            if our_turn is None:
                our_turn = placement != last_handled
            if not our_turn or placement == last_handled:
                continue

            try:
                new_handled, status = await make_move(page, cfg, engine, stop, emit, last_handled)
            except Exception as e:
                if stop is not None and stop.is_set():
                    _say(emit, "остановлен")
                    return "stopped"
                _say(emit, f"сбой хода ({type(e).__name__}: {e}) — перезапускаю движок и продолжаю")
                try:
                    engine.restart()
                except Exception:
                    pass
                await asyncio.sleep(1.0)
                continue
            if stop is not None and stop.is_set():
                _say(emit, "остановлен")
                return "stopped"
            if status == "moved" and new_handled:
                last_handled = new_handled
                fail_logged_for = None
            elif status == "failed":
                # never mark the position as handled on failure: otherwise the bot freezes forever
                if fail_logged_for != placement:
                    fail_logged_for = placement
                    _say(emit, f"не смог применить ход из позиции {placement} — пробую ещё раз")
                await asyncio.sleep(0.5)


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="chess.com auto-player")
    ap.add_argument("--profile", default="./chess_profile", help="persistent Chromium profile dir")
    ap.add_argument("--stockfish", default="./stockfish.exe", help="path to stockfish binary")
    ap.add_argument("--url", default="https://www.chess.com/play/computer")
    ap.add_argument("--cdp", default=None, help="attach to a running browser by CDP url, e.g. http://127.0.0.1:9222")
    ap.add_argument("--username", default="", help="chess.com nickname, enables post-game accuracy report")
    ap.add_argument("--skill", type=int, default=15, help="UCI Skill Level 0-20")
    ap.add_argument("--movetime", type=int, default=300, help="ms per move")
    ap.add_argument("--weak", type=float, default=0.05, help="chance to pick a non-best line within --max-loss cp")
    ap.add_argument("--max-loss", type=int, default=40, help="max centipawn loss for weak moves")
    ap.add_argument("--min-delay", type=float, default=1.2)
    ap.add_argument("--max-delay", type=float, default=5.5)
    ap.add_argument("--auto-next", action="store_true", help="сам запускать следующую партию после окончания")
    ap.add_argument("--games", type=int, default=0, help="партий в серии при --auto-next (0 = без остановки)")
    return ap.parse_args()


def main() -> None:
    cfg = parse_args()
    engine = Stockfish(cfg.stockfish, skill=cfg.skill)
    try:
        asyncio.run(play(cfg, engine))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
