"""Find tempting opponent mistakes in a family's book, to choose Punish items from.

For every book position where the *opponent* is to move (Black in your White openings,
White in your Black defences), every legal move is scored twice:
  - a shallow search (what a quick look suggests), and
  - a deep search (the truth).
A move is a *tempting mistake* when the shallow search rates it close to the best move,
but the deep search shows it loses at least MIN_LOSS centipawns. Book moves are skipped.

Usage (from the repository root):
    python3 tools/survey_mistakes.py ruylopez kingsindian > survey.json
Needs python-chess and Stockfish (brew install stockfish). This is a research tool:
its output is for choosing and checking items by hand, not shipped in the trainer.
"""
import json
import sys
from pathlib import Path

import chess
import chess.engine

ROOT = Path(__file__).resolve().parent.parent
ENGINE = '/opt/homebrew/bin/stockfish'
SHALLOW_DEPTH = 6
DEEP_DEPTH = 18
TEMPTING = 40       # within this many centipawns of the best move at shallow depth
MIN_LOSS = 100      # loses at least this much at deep depth
MAX_PLY = 18        # only look at the opening's early positions


def cp(score, colour):
    return score.pov(colour).score(mate_score=10000)


def survey(family, engine):
    data = json.loads((ROOT / 'data' / 'openings.json').read_text())
    lines = data[family]
    you = chess.WHITE if lines[0]['side'] == 'White' else chess.BLACK
    them = not you

    # Book positions where the opponent moves, with the book moves played there.
    book = {}
    for line in lines:
        board = chess.Board()
        for i, san in enumerate(line['moves'][:MAX_PLY]):
            if board.turn == them:
                key = board.fen()
                entry = book.setdefault(key, {'moves': ' '.join(line['moves'][:i]), 'book': set()})
                entry['book'].add(san)
            board.push_san(san)

    found = []
    for n, (fen, entry) in enumerate(book.items(), 1):
        board = chess.Board(fen)
        print(f'[{family}] {n}/{len(book)} {entry["moves"] or "(start)"}', file=sys.stderr)
        legal = list(board.legal_moves)
        shallow = engine.analyse(board, chess.engine.Limit(depth=SHALLOW_DEPTH), multipv=len(legal))
        best_shallow = cp(shallow[0]['score'], them)
        deep_best = cp(engine.analyse(board, chess.engine.Limit(depth=DEEP_DEPTH))['score'], them)
        for info in shallow:
            move = info['pv'][0]
            san = board.san(move)
            if san in entry['book'] or best_shallow - cp(info['score'], them) > TEMPTING:
                continue
            board.push(move)
            deep = engine.analyse(board, chess.engine.Limit(depth=DEEP_DEPTH))
            board.pop()
            after = cp(deep['score'], them)
            loss = deep_best - after
            if loss < MIN_LOSS:
                continue
            # The punishing line, from the position after the mistake.
            pv_board = board.copy()
            pv_board.push(move)
            pv = []
            for m in deep.get('pv', [])[:10]:
                pv.append(pv_board.san(m))
                pv_board.push(m)
            found.append({
                'family': family, 'moves': entry['moves'], 'mistake': san, 'book_here': sorted(entry['book']),
                'loss': loss, 'eval_for_you': -after, 'punish_pv': ' '.join(pv),
            })
    found.sort(key=lambda f: -f['loss'])
    return found


def main():
    engine = chess.engine.SimpleEngine.popen_uci(ENGINE)
    engine.configure({'Threads': 8, 'Hash': 512})
    results = []
    try:
        for family in sys.argv[1:]:
            results += survey(family, engine)
    finally:
        engine.quit()
    json.dump(results, sys.stdout, indent=1)


if __name__ == '__main__':
    main()
