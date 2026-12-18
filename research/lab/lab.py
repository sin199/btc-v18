"""Command-line entry point; no trading, notifications, scheduling or deployment."""
import argparse,sys,json,html,csv
from pathlib import Path
from core import *
import data,collect,registry,runner,evaluate,leaderboard,baseline
def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='cmd',required=True)
    def add(name,*args):
        a=sub.add_parser(name)
        for x in args:a.add_argument(x,type=Path)
        return a
    add('archive','research','output');a=add('capture','output');a.add_argument('--venue',choices=VENUES,required=True)
    add('normalize','raw','output')
    a=add('merge','output');a.add_argument('inputs',type=Path,nargs='+')
    add('inspect','dataset')
    a=add('register','lab','spec','package');a.add_argument('--ack-reviewed-model',action='store_true',required=True)
    add('replay','experiment','dataset','output');add('record','experiment','dataset');add('seal','experiment','output')
    add('evaluate','experiment','dataset','decisions','output')
    a=add('archive-model','research','output');a.add_argument('--method',choices=('R15','Neutral','Price'),required=True)
    a=add('deployment-model','output');a.add_argument('--neutral',action='store_true')
    a=add('board','output');a.add_argument('results',type=Path,nargs='+')
    add('compare','candidate','baseline','output')
    a=add('failure','experiment');a.add_argument('--stage',required=True);a.add_argument('--reason',required=True)
    a=add('catalog','lab','output')
    a=p.parse_args();c=a.cmd
    if c=='archive':result=data.archive(a.research,a.output)
    elif c=='capture':result=collect.capture(a.venue,a.output)
    elif c=='normalize':result=data.from_packets(a.raw,a.output)
    elif c=='merge':result=data.merge(a.output,a.inputs)
    elif c=='inspect':result=data.load(a.dataset)[0]
    elif c=='register':result=str(registry.register(a.lab,read(a.spec),a.package))
    elif c=='replay':result=runner.replay(a.experiment,a.dataset,a.output)
    elif c=='record':result=runner.record(a.experiment,a.dataset)
    elif c=='seal':result=runner.seal(a.experiment,a.output)
    elif c=='evaluate':result=evaluate.evaluate(a.experiment,a.dataset,a.decisions,a.output)['result_id']
    elif c=='archive-model':result=baseline.archive_package(a.research,a.output,a.method)
    elif c=='deployment-model':result=baseline.deploy_package(a.output,a.neutral)
    elif c=='board':result=leaderboard.board([leaderboard.load_result(x) for x in a.results]);put(a.output,result)
    elif c=='compare':result=leaderboard.paired(leaderboard.load_result(a.candidate),leaderboard.load_result(a.baseline));put(a.output,result)
    elif c=='failure':result=str(registry.failure(a.experiment,a.stage,a.reason))
    elif c=='catalog':
        result=[]
        for root in sorted((a.lab/'experiments').glob('*')):
            try:
                r=registry.open_registration(root);result.append(dict(registration=r,failures=[read(x) for x in sorted((root/'failures').glob('*.json'))]))
            except Exception as e:result.append(dict(experiment=root.name,integrity_error=str(e)))
        put(a.output,result)
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
if __name__=='__main__':main()
