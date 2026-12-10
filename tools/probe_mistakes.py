"""Test candidate opponent mistakes with Stockfish, to write Punish items from.

Give it lines of the form   family | moves up to the position | candidate mistake(s)
(one per line, on stdin). For each candidate it prints what the move costs, how good the
position then is for you, and the engine's punishing lines (your best few moves, each
with its continuation).

Usage (from the repository root):
    python3 tools/probe_mistakes.py < candidates.txt
Needs python-chess and Stockfish. A research tool; nothing here ships in the trainer.
"""
import json
import sys
from pathlib import Path

import chess
import chess.engine

ROOT = Path(__file__).resolve().parent.parent
ENGINE = '/opt/homebrew/bin/stockfish'
DEPTH = 18


def cp(score, colour):
    return score.pov(colour).score(mate_score=10000)


def main():
    data = json.loads((ROOT / 'data' / 'openings.json').read_text())
    engine = chess.engine.SimpleEngine.popen_uci(ENGINE)
    engine.configure({'Threads': 8, 'Hash': 512})
    limit = chess.engine.Limit(depth=DEPTH)
    try:
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw or raw.startswith('#'):
                continue
            family, moves, candidates = [part.strip() for part in raw.split('|')]
            you = chess.WHITE if data[family][0]['side'] == 'White' else chess.BLACK
            them = not you
            board = chess.Board()
            for san in moves.split():
                board.push_san(san)
            best_before = engine.analyse(board, limit)
            best_score = cp(best_before['score'], them)
            best_move = board.san(best_before['pv'][0])
            for cand in candidates.split():
                try:
                    move = board.parse_san(cand)
                except ValueError:
                    print(f'{family} | {moves} | {cand}: ILLEGAL\n'); continue
                board.push(move)
                infos = engine.analyse(board, limit, multipv=3)
                after = cp(infos[0]['score'], them)
                print(f'{family} | {moves} | {cand}  cost {best_score - after}cp '
                      f'(their best was {best_move})  you {-after:+}cp')
                for info in infos:
                    b = board.copy()
                    line = []
                    for m in info['pv'][:12]:
                        line.append(b.san(m))
                        b.push(m)
                    print(f'    {cp(info["score"], you):+5}  {" ".join(line)}')
                print()
                board.pop()
    finally:
        engine.quit()


if __name__ == '__main__':
    main()
