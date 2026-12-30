"""Per-database scheduling and accounting for the profiled campaigns."""
from collections import Counter, defaultdict
import os
import random


class Feedback:
    def __init__(self):
        self.trials, self.hits = Counter(), Counter()
        self.seen, self.different = defaultdict(set), defaultdict(set)
        self.observed, self.contrasts = Counter(), Counter()
        self.schedule, self.passed = [], []

    def choose(self, key, weights, only, guided, replay=None):
        # Drawing the usual choice even on replay keeps the generator's RNG in sync.
        r = random.Random(key)
        def draw(r): return r.choice(only) if only else r.choices(list(weights), weights.values())[0]
        name = draw(r)
        if replay is not None:
            name = replay[len(self.schedule)]
        elif guided and len(self.schedule) % 2:
            other = random.Random(key + '/alternatives')
            names = [name] + [draw(other) for _ in range(3)]
            name = max(names, key=lambda k: (1 + self.hits[k]) / (1 + self.trials[k]))
        self.schedule.append(name)
        self.trials[name] += 1
        return name, r

    def record(self, name, profiles):
        """Credit a case once, only after all its comparisons pass."""
        union = frozenset.union(*profiles)
        delta = union - frozenset.intersection(*profiles)
        if union - self.seen[name] or delta - self.different[name]:
            self.hits[name] += 1
        self.seen[name].update(union)
        self.different[name].update(delta)
        self.observed.update(union)
        self.contrasts.update(delta)
        return bool(delta)


def cpu_used(sessions=()):
    """os.times includes reaped children. Add live pipes at Linux budget checks."""
    t = os.times()
    seconds = t.user + t.system + t.children_user + t.children_system
    for s in sessions:
        if not s.live or not (p := s.live._engine._process): continue
        try:
            with open(f'/proc/{p.pid}/stat') as f:
                ticks = f.read().rsplit(')', 1)[1].split()[11:13]
        except FileNotFoundError: continue
        seconds += sum(map(int, ticks)) / os.sysconf('SC_CLK_TCK')
    return seconds
