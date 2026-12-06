from pathlib import Path
import argparse,json
parser=argparse.ArgumentParser(description='Write the UE editor Blueprint graph specification.')
parser.add_argument('output',type=Path)
parser.add_argument('--asset-root',default='/Game/Levels/Testing/ALCT/WangshuRaid')
parser.add_argument('--parent-mode',default='/Game/AdvancedLocomotionV4/Blueprints/GameModes/ALS_GameMode_SP.ALS_GameMode_SP_C')
args=parser.parse_args()
root=args.asset_root.rstrip('/')
path=lambda n:root+'/'+n
cls=lambda n:'@'+path(n)+'.'+n+'_C'
def engine(n):return '/Script/Engine.'+n
class Graph:
 def __init__(self,override=None):
  self.g={'nodes':[],'links':[]}
  if override:self.g['override']=override
 def n(self,id,kind,fn='',cl='',x=0,y=0,**defaults):
  self.g['nodes'].append(dict(id=id,kind=kind,fn=fn,**{'class':cl},x=x,y=y,defaults=defaults))
 def call(self,id,cl,fn,x,y,**defaults):
  self.n(id,'call',fn,engine(cl) if '.' not in cl else cl,x,y,**defaults)
 def wire(self,*pairs):
  for p in pairs:self.g['links'].append(p.split('>'))
 def chain(self,*nodes):
  for a,b in zip(nodes,nodes[1:]):self.wire(a+'.then>'+b+'.execute')
A=[dict(path=path('WBP_WangshuBoarding'),text='正在撤离  ·  请在舱内停留 3 秒'),dict(path=path('WBP_WangshuDeparted'),text='撤离成功  ·  4 秒后进入下一局')]
G=Graph('ChoosePlayerStart')
G.call('starts','GameplayStatics','GetAllActorsOfClassWithTag',250,30,ActorClass='@/Script/Engine.PlayerStart',Tag='Wangshu.RaidStart')
G.n('pick','array','Array_Random',engine('KismetArrayLibrary'),570,180)
G.wire('entry.then>starts.execute','starts.OutActors>pick.TargetArray','starts.then>result.execute','pick.OutItem>result.ReturnValue')
A.append(dict(path=path('BP_WangshuRaidMode'),parent=args.parent_mode,graphs=[G.g]))
G=Graph()
def var(id,name,x,y):G.n(id,'get',name,x=x,y=y)
def setv(id,name,x,y,**kw):G.n(id,'set',name,x=x,y=y,**kw)
def timer(id,fn,sec,x,y):
 G.call(id,'KismetSystemLibrary','K2_SetTimer',x,y,FunctionName=fn,Time=str(sec));G.wire('self.self>'+id+'.Object')
def create(id,name,x,y):
 G.call(id,'/Script/UMG.WidgetBlueprintLibrary','Create',x,y,WidgetType=cls(name));G.wire('controller.ReturnValue>'+id+'.OwningPlayer')
def hud(id,wid,x,y):
 G.call(id,'/Script/UMG.UserWidget','AddToViewport',x,y,ZOrder='30');G.wire(wid+'.ReturnValue>'+id+'.self')
G.n('self','self',x=0,y=650);G.call('controller','GameplayStatics','GetPlayerController',0,810,PlayerIndex='0')
G.n('begin','event','ReceiveBeginPlay',x=0,y=0)
var('random','RandomService',0,260);var('locked','NeedsCondition',0,460)
G.call('rnd','KismetMathLibrary','RandomBool',200,180);G.call('nr','KismetMathLibrary','Not_PreBool',195,315)
G.call('or','KismetMathLibrary','BooleanOR',390,195);G.call('nl','KismetMathLibrary','Not_PreBool',390,490);G.call('and','KismetMathLibrary','BooleanAND',605,245)
setv('open','ExitAvailable',790,0);G.wire('random.RandomService>nr.A','nr.ReturnValue>or.A','rnd.ReturnValue>or.B','locked.NeedsCondition>nl.A','or.ReturnValue>and.A','nl.ReturnValue>and.B','and.ReturnValue>open.ExitAvailable');G.chain('begin','open')
def signals(prev,suffix,x,y):
 for j,component in enumerate(['OpenLamp','ClosedLamp']):
  name='lamp'+suffix+str(j);var(name,component,x+j*280,y+140);G.call(name+'Show','SceneComponent','SetVisibility',x+j*280,y)
  G.wire(name+'.'+component+'>'+name+'Show.self')
  if j==0:G.wire(prev+'.Output_Get>'+name+'Show.bNewVisibility');G.chain(prev,name+'Show')
  else:
   G.call('neg'+suffix,'KismetMathLibrary','Not_PreBool',x+190,y+245);G.wire(prev+'.Output_Get>neg'+suffix+'.A','neg'+suffix+'.ReturnValue>'+name+'Show.bNewVisibility');G.chain('lamp'+suffix+'0Show',name+'Show')
signals('open','Init',1020,0)
G.n('unlock','custom','UnlockExit',x=0,y=950);setv('unl','ExitAvailable',300,950,ExitAvailable='true');G.chain('unlock','unl');signals('unl','Unlock',550,950)
G.call('player','GameplayStatics','GetPlayerPawn',0,1390,PlayerIndex='0')
for j,(event,fn) in enumerate([('enter','ReceiveActorBeginOverlap'),('leave','ReceiveActorEndOverlap')]):
 y=1520+j*650;G.n(event,'event',fn,x=0,y=y);G.call(event+'eq','KismetMathLibrary','EqualEqual_ObjectObject',220,y+100);G.wire(event+'.OtherActor>'+event+'eq.A','player.ReturnValue>'+event+'eq.B')
 G.n(event+'branch','branch',x=460,y=y);G.wire(event+'eq.ReturnValue>'+event+'branch.Condition',event+'.then>'+event+'branch.execute')
 G.n(event+'ready','branch',x=670,y=y);G.wire(event+'branch.then>'+event+'ready.execute')
 if j==0:
  var('available','ExitAvailable',490,y+165);G.wire('available.ExitAvailable>enterready.Condition')
  create('boarding','WBP_WangshuBoarding',895,y);setv('banner','BoardingPrompt',1140,y);G.wire('boarding.ReturnValue>banner.BoardingPrompt');hud('showBoard','boarding',1390,y);timer('hold','CompleteExtraction',3,1630,y);setv('holding','InsideBoarding',1870,y,InsideBoarding='true')
  G.chain('enterready','boarding','banner','showBoard','hold','holding')
 else:
  var('isHolding','InsideBoarding',485,y+120);G.wire('isHolding.InsideBoarding>leaveready.Condition')
  G.call('cancel','KismetSystemLibrary','K2_ClearTimer',880,y,FunctionName='CompleteExtraction');G.wire('self.self>cancel.Object')
  var('widgetRef','BoardingPrompt',1120,y+130);G.call('remove','/Script/UMG.Widget','RemoveFromParent',1120,y);G.wire('widgetRef.BoardingPrompt>remove.self');setv('clear','InsideBoarding',1350,y,InsideBoarding='false');G.chain('leaveready','cancel','remove','clear')
G.n('complete','custom','CompleteExtraction',x=0,y=2870)
G.call('overlap','Actor','IsOverlappingActor',0,3040);G.wire('player.ReturnValue>overlap.Other')
G.n('overBranch','branch',x=230,y=2870);G.wire('overlap.ReturnValue>overBranch.Condition');G.chain('complete','overBranch')
setv('done','InsideBoarding',450,2870,InsideBoarding='false');var('prompt','BoardingPrompt',460,3040);G.call('hideBoard','/Script/UMG.Widget','RemoveFromParent',680,2870);G.wire('prompt.BoardingPrompt>hideBoard.self')
create('success','WBP_WangshuDeparted',895,2870);hud('showEnd','success',1110,2870)
G.call('movement','Controller','SetIgnoreMoveInput',1350,2870,bNewMoveInput='true');G.wire('controller.ReturnValue>movement.self')
setv('completed','HasDeparted',1570,2870,HasDeparted='true');timer('again','NextRaid',4,1800,2870)
G.chain('overBranch','done','hideBoard','success','showEnd','movement','completed','again')
G.n('next','custom','NextRaid',x=0,y=3500);G.call('level','GameplayStatics','GetCurrentLevelName',0,3650,bRemovePrefixString='true')
G.call('name','KismetStringLibrary','Conv_StringToName',270,3650);G.call('reload','GameplayStatics','OpenLevel',550,3500);G.wire('level.ReturnValue>name.InString','name.ReturnValue>reload.LevelName');G.chain('next','level','reload')
v=[dict(type='bool',name=n) for n in ('RandomService','NeedsCondition','ExitAvailable','InsideBoarding','HasDeparted')]+[dict(type='object',name='BoardingPrompt',**{'class':'/Script/UMG.UserWidget'})]
signalspec=[dict(name='OpenLamp',mat='/Engine/EngineDebugMaterials/VertexColorViewMode_GreenOnly.VertexColorViewMode_GreenOnly',width=1.16),dict(name='ClosedLamp',mat='/Engine/EngineDebugMaterials/VertexColorViewMode_RedOnly.VertexColorViewMode_RedOnly',width=.42)]
A.append(dict(path=path('BP_WangshuExtractionBay'),parent=engine('TriggerBox'),vars=v,signals=signalspec,graphs=[G.g]))
args.output.write_text(json.dumps({'assets':A},ensure_ascii=False),encoding='utf8')
