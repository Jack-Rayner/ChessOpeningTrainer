"""Check the Punish positions in tools/punish.py with Stockfish and write data/punish.json.

Every item is checked for:
  - legal moves, and a set-up that follows a real book line in its family;
  - (trap / edge) the opponent's last move really is off book and really is a mistake;
  - (warning) the bait really loses;
  - every move accepted as yours is close to the engine's best (good alternatives the
    item doesn't list are reported, so nothing sound is marked wrong);
  - each scripted reply is the opponent's best defence (or close to it);
  - the position at the end is still clearly better for you.

Usage (from the repository root):  python3 tools/build_punish.py
Needs python-chess and Stockfish (brew install stockfish). Prints a report; writes
data/punish.json only when there are no errors.
"""
import json
import sys
from pathlib import Path

import chess
import chess.engine

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from punish import PUNISH  # noqa: E402

ENGINE = '/opt/homebrew/bin/stockfish'
DEPTH = 20
ACCEPT = 60          # an accepted move may be at most this far below the engine's best
SUGGEST = 25         # engine moves this close to the best, but not listed, are reported
MIN_MISTAKE = {'trap': 80, 'edge': 40}   # what the opponent's mistake must cost
FINAL = {'trap': 100, 'edge': 40}         # how much better you must be at the end
BAIT = 100           # the bait must be at least this much worse than the best move
DEFENCE = 50         # a scripted reply may be at most this far below the opponent's best


def score(info, colour):
    return info['score'].pov(colour).score(mate_score=10000)


def analyse(engine, board, multipv=1):
    infos = engine.analyse(board, chess.engine.Limit(depth=DEPTH, time=4), multipv=multipv)
    return infos if isinstance(infos, list) else [infos]


def check_item(engine, family, item, book_lines, you):
    errors, notes = [], []
    them = not you
    board = chess.Board()
    try:
        for san in item['moves']:
            board.push_san(san)
    except ValueError as e:
        return [f'illegal set-up move ({e})'], notes

    setup = ' '.join(item['moves'][:-1])
    # How far the set-up follows a book line (traps can arise a few moves past the book).
    book_depth = 0
    for n in range(len(item['moves']) - 1, 0, -1):
        prefix = ' '.join(item['moves'][:n])
        if any(line == prefix or line.startswith(prefix + ' ') for line in book_lines):
            book_depth = n
            break
    in_book = book_depth == len(item['moves']) - 1
    if book_depth < 5:
        errors.append(f'set-up leaves the book after only {book_depth} moves')
    elif not in_book:
        notes.append(f'set-up follows the book for {book_depth} of {len(item["moves"]) - 1} moves')

    last = item['moves'][-1]
    if item['type'] in ('trap', 'edge'):
        # The last move is the opponent's mistake: off book, and it costs something.
        if board.turn != you:
            errors.append("after the set-up it should be your move")
        before = chess.Board()
        for san in item['moves'][:-1]:
            before.push_san(san)
        played_here = {line.split()[len(item['moves']) - 1] for line in book_lines
                       if in_book and line.startswith(setup + ' ') and len(line.split()) >= len(item['moves'])}
        if last in played_here:
            notes.append(f'{last} is a dubious sideline in the book data')
        best_before = score(analyse(engine, before)[0], them)
        after = score(analyse(engine, board)[0], them)
        cost = best_before - after
        notes.append(f'mistake {last} costs {cost}cp; you are then {-after:+}cp')
        if cost < MIN_MISTAKE[item['type']]:
            errors.append(f'the mistake only costs {cost}cp')

    # Walk the solution.
    for i, step in enumerate(item['steps']):
        if 'you' in step:
            infos = analyse(engine, board, multipv=6)
            best = score(infos[0], you)
            by_move = {board.san(info['pv'][0]): score(info, you) for info in infos}
            for san in step['you']:
                try:
                    move = board.parse_san(san)
                except ValueError:
                    errors.append(f'step {i}: {san} is illegal'); continue
                if san not in by_move:
                    board.push(move)
                    by_move[san] = score(analyse(engine, board)[0], you)
                    board.pop()
                if best - by_move[san] > ACCEPT:
                    errors.append(f'step {i}: {san} is {best - by_move[san]}cp worse than {board.san(infos[0]["pv"][0])}')
            missing = [m for m, v in by_move.items() if best - v <= SUGGEST and m not in step['you']]
            if missing:
                notes.append(f'step {i}: engine also likes {", ".join(missing)} (best {best:+}cp)')
            if i == 0 and item.get('bait'):
                bait = item['bait']['move']
                try:
                    move = board.parse_san(bait)
                except ValueError:
                    errors.append(f'bait {bait} is illegal')
                else:
                    board.push(move)
                    bait_score = score(analyse(engine, board)[0], you)
                    board.pop()
                    notes.append(f'bait {bait}: {bait_score:+}cp vs best {best:+}cp')
                    if best - bait_score < BAIT:
                        errors.append(f'bait {bait} is only {best - bait_score}cp worse than the best move')
            board.push_san(step['you'][0])
        else:
            infos = analyse(engine, board, multipv=3)
            best = score(infos[0], them)
            best_san = board.san(infos[0]['pv'][0])
            san = step['them']
            try:
                move = board.parse_san(san)
            except ValueError:
                errors.append(f'step {i}: reply {san} is illegal'); break
            board.push(move)
            got = score(analyse(engine, board)[0], them)
            if best - got > DEFENCE:
                errors.append(f'step {i}: reply {san} is {best - got}cp worse than the best defence, {best_san}')
    final = score(analyse(engine, board)[0], you)
    notes.append(f'final position: {final:+}cp for you')
    if item['type'] != 'warning' and final < FINAL[item['type']]:
        errors.append(f'the final position is only {final:+}cp for you')
    return errors, notes


def main():
    data = json.loads((ROOT / 'data' / 'openings.json').read_text())
    engine = chess.engine.SimpleEngine.popen_uci(ENGINE)
    engine.configure({'Threads': 8, 'Hash': 512})
    total_errors = 0
    out = {}
    try:
        for family, items in PUNISH.items():
            you = chess.WHITE if data[family][0]['side'] == 'White' else chess.BLACK
            book_lines = [' '.join(l['moves']) for l in data[family]]
            ids = set()
            for item in items:
                if item['id'] in ids:
                    print(f'DUPLICATE ID {item["id"]}'); total_errors += 1
                ids.add(item['id'])
                errors, notes = check_item(engine, family, item, book_lines, you)
                status = 'OK ' if not errors else 'ERR'
                print(f'{status} {family}/{item["id"]}: {item["title"]}')
                for n in notes:
                    print(f'      {n}')
                for e in errors:
                    print(f'   !! {e}')
                total_errors += len(errors)
            out[family] = items
    finally:
        engine.quit()
    print(f'\n{sum(len(v) for v in PUNISH.values())} items, {total_errors} errors')
    if total_errors:
        sys.exit(1)
    with open(ROOT / 'data' / 'punish.json', 'w') as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write('\n')


if __name__ == '__main__':
    main()
