import sys, time
sys.path.insert(0, '/home/hatch/workspace/custom-connectors/custom.discord/bin')
import discord_api

OLD = '1570400839732957265'
NEW = '1574627148185075774'
CAT_ID = '1571550215117209621'  # 📱エージェントルーム

old = discord_api.call('GET', f'/guilds/{OLD}/channels')
by_id = {c['id']: c for c in old}
new_channels = discord_api.call('GET', f'/guilds/{NEW}/channels')
new_existing = {c['name'] for c in new_channels}

children = sorted([c for c in old if c.get('parent_id') == CAT_ID], key=lambda x: x['position'])
pair_rooms = [by_id['1574706408534970469'], by_id['1574706411022319657']]

created = []

def create(name, typ, topic, parent=None, pos=None):
    if name in new_existing:
        print('SKIP (exists): ' + name)
        return None
    payload = {'name': name, 'type': typ}
    if topic:
        payload['topic'] = topic
    if parent:
        payload['parent_id'] = parent
    if pos is not None:
        payload['position'] = pos
    r = discord_api.call('POST', f'/guilds/{NEW}/channels', payload)
    created.append((name, r['id']))
    print('CREATED: ' + name + ' -> ' + r['id'] + ' (type=' + str(typ) + ')')
    time.sleep(0.6)
    return r['id']

cat = by_id[CAT_ID]
new_cat_id = create(cat['name'], 4, '', None, 1)
if new_cat_id is None:
    for c in discord_api.call('GET', f'/guilds/{NEW}/channels'):
        if c['name'] == cat['name'] and c['type'] == 4:
            new_cat_id = c['id']

for c in children:
    create(c['name'], c['type'], c.get('topic') or '', new_cat_id, c['position'])
for c in pair_rooms:
    create(c['name'], c['type'], c.get('topic') or '', None, c['position'])

print('TOTAL CREATED:', len(created))
