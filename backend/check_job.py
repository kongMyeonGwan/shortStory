"""Deep diagnostic: check the full story state trace."""
import json, os

base = r'd:\bibe\short\backend\outputs\365fecde'

# Check story_state_trace 
with open(os.path.join(base, 'story_state_trace.json'), 'r', encoding='utf-8') as f:
    trace = json.load(f)

print("=== TRACE OVERVIEW ===")
print(f"ruleset: {trace.get('ruleset')}")
print(f"scene_states count: {len(trace.get('scene_states', []))}")

scene_states = trace.get('scene_states', [])
for ss in scene_states:
    sn = ss.get('scene_number')
    events = [e.get('type') for e in ss.get('events', [])]
    state = ss.get('state', {})
    ruby = state.get('ruby') if isinstance(state, dict) else '?'
    gold = state.get('gold_leaf') if isinstance(state, dict) else '?'
    print(f"  scene {sn}: events={events}  ruby={ruby} gold={gold}")

# Check story_continuity_qa_report
with open(os.path.join(base, 'story_continuity_qa_report.json'), 'r', encoding='utf-8') as f:
    cont_qa = json.load(f)
print()
print(f"=== CONTINUITY QA ===")
print(f"status: {cont_qa.get('status')}")
issues = cont_qa.get('issues', [])
print(f"issue_count: {len(issues)}")
for i in issues[:5]:
    print(f"  {i.get('rule_id', '?')}: {str(i.get('reason', ''))[:200]}")

# Check all 10 script scenes for the story flow
with open(os.path.join(base, 'script.json'), 'r', encoding='utf-8') as f:
    script = json.load(f)

print()
print("=== ALL SCENE NARRATIONS ===")
for scene in script.get('scenes', []):
    sn = scene.get('scene_number')
    narr = scene.get('narration', '')[:120]
    print(f"  scene {sn}: {narr}")

# Check blueprint beats
with open(os.path.join(base, 'story_blueprint.json'), 'r', encoding='utf-8') as f:
    bp = json.load(f)
    
print()
print("=== BLUEPRINT BEATS ===")
for b in bp.get('beats', []):
    print(f"  scene {b.get('scene_number')}: event={b.get('event')}  visual_goal={str(b.get('visual_goal',''))[:80]}")
