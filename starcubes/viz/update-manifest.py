#!/usr/bin/env python3
"""Regenerate replays/manifest.json from all replay JSONs in replays/."""

import json, os
from pathlib import Path

REPLAYS_DIR = Path(__file__).parent / "replays"

def make_label(filename, meta):
    """Generate a human-readable label from filename and metadata."""
    name = filename.replace('.json', '').replace('_', ' ')
    winner = meta.get('winner')
    p0 = meta.get('p0_name') or meta.get('p0_agent', '')
    p1 = meta.get('p1_name') or meta.get('p1_agent', '')
    
    # Try to parse from filename if no metadata names
    if not p0 and 'vs' in name:
        parts = name.split(' vs ')
        if len(parts) == 2:
            clean = lambda s: s.strip().replace('smart llm', 'Smart LLM').replace('basic llm', 'Basic LLM').replace('heuristic', 'Heuristic').replace('random', 'Random').replace('reasoning', 'Reasoning').replace('tournament ', '')
            p0 = clean(parts[0])
            p1_raw = parts[1].strip()
            seed_parts = p1_raw.split(' seed')
            p1 = clean(seed_parts[0])
            seed = seed_parts[1] if len(seed_parts) > 1 else ''
        else:
            return name
    
    if not p0:
        return name
    
    label = f"{p0} vs {p1}"
    if 'seed' in name:
        import re
        m = re.search(r'seed\s*(\d+)', name)
        if m: label += f" (seed {m.group(1)})"
    
    if winner == 0:
        label += f" — {p0} wins"
    elif winner == 1:
        label += f" — {p1} wins"
    elif winner is not None:
        label += " — Draw"
    
    return label

def main():
    manifest = []
    for f in sorted(REPLAYS_DIR.iterdir()):
        if f.suffix != '.json' or f.name == 'manifest.json':
            continue
        with open(f) as fh:
            data = json.load(fh)
        if 'frames' not in data:
            continue
        
        meta = data.get('metadata', {})
        manifest.append({
            'file': f.name,
            'label': make_label(f.name, meta),
            'frames': len(data['frames']),
        })
    
    out = REPLAYS_DIR / 'manifest.json'
    with open(out, 'w') as fh:
        json.dump(manifest, fh, indent=2)
    
    print(f"Wrote {len(manifest)} entries to {out}")
    for m in manifest:
        print(f"  {m['label']} ({m['frames']} turns)")

if __name__ == '__main__':
    main()
