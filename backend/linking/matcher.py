"""纯匹配逻辑。每个端点按所在文档和 GlobalId 确定，绝不依靠 STEP 顺序凑对。"""
from collections import defaultdict, Counter


def group(items,key):
    out=defaultdict(list)
    for item in items:
        out[item.get(key)].append(item)
    return out


def match(rules, source, target):
    issues, candidates, stats = [], {}, {}

    def flag(why,rule,value,left,right):
        issues.append(dict(reason=why,rule_id=rule,value=value,
                           source=[x.brief() for x in left],target=[x.brief() for x in right]))

    for rule in rules:
        left = source.select(rule.from_filter)
        right = target.select(rule.to_filter)
        stats[rule.id] = dict(rule_id=rule.id, source=len(left),target=len(right),matched=0,issues=0)
        a,b = group(left,rule.match_by),group(right,rule.match_by)
        if not a and not b:
            flag('empty_filter',rule.id,None,[],[])
        # 名称只确定每条规则内部的展示顺序，配对键始终取规则的 match_by。
        def order(value):
            item=(a.get(value) or b.get(value))[0]
            return item.get('Name') or '', value or ''
        for key in sorted(set(a)|set(b),key=order):
            x,y = a.get(key,[]),b.get(key,[])
            if any(not source.valid(i) for i in x) or any(not target.valid(i) for i in y):
                flag('invalid_identifier',rule.id,key,x,y)
            elif not key:
                flag('missing_value',rule.id,key,x,y)
            elif len(x)>1 or len(y)>1:
                flag('ambiguous',rule.id,key,x,y)
            elif not x or not y:
                flag('unmatched',rule.id,key,x,y)
            else:
                pair=(x[0].guid,y[0].guid)
                if pair not in candidates:
                    candidates[pair] = dict(source=x[0],target=y[0],rules=[],values={})
                candidates[pair]['rules'].append(rule.id)
                candidates[pair]['values'][rule.id]=key

    # 相同的端点对由多条规则命中时合并证据。不同规则导致一对多时全部转入复核。
    from_count=Counter(x for x,_ in candidates)
    to_count=Counter(y for _,y in candidates)
    links=[]
    for (src,dst),row in candidates.items():
        left,right=row['source'],row['target']
        if from_count[src]>1 or to_count[dst]>1:
            for key in row['rules']:
                flag('conflict',key,row['values'][key],[left],[right])
            continue
        for key in row['rules']:
            stats[key]['matched']+=1
        links.append(dict(id=f'L-{len(links)+1:04d}',rule_ids=row['rules'],values=row['values'],
                          source=left.brief(),target=right.brief()))
    for issue in issues:
        stats[issue['rule_id']]['issues']+=1
    return dict(links=links,issues=issues,rule_stats=list(stats.values()),
                summary=dict(link_count=len(links),issue_count=len(issues),
                             reasons=dict(Counter(i['reason'] for i in issues))))
