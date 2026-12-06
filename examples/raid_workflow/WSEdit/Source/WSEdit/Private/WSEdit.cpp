#include "Modules/ModuleManager.h"
#include "HAL/IConsoleManager.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Serialization/JsonSerializer.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "Engine/Blueprint.h"
#include "Engine/TriggerBox.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/SCS_Node.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Materials/MaterialInterface.h"
#include "EdGraphSchema_K2.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "K2Node_CallFunction.h"
#include "K2Node_CallArrayFunction.h"
#include "K2Node_Event.h"
#include "K2Node_CustomEvent.h"
#include "K2Node_IfThenElse.h"
#include "K2Node_Self.h"
#include "K2Node_VariableGet.h"
#include "K2Node_VariableSet.h"
#include "K2Node_FunctionEntry.h"
#include "K2Node_FunctionResult.h"
#include "WidgetBlueprint.h"
#include "Blueprint/WidgetBlueprintGeneratedClass.h"
#include "Blueprint/WidgetTree.h"
#include "Blueprint/UserWidget.h"
#include "Components/TextBlock.h"
#include "Components/CanvasPanel.h"
#include "Components/CanvasPanelSlot.h"
#include "UObject/SavePackage.h"
using J=TSharedPtr<FJsonObject>;
static FString S(J O,const TCHAR* K){FString V;O->TryGetStringField(K,V);return V;}
static UClass* Cl(const FString& N){return LoadObject<UClass>(nullptr,*N);}
static bool Fail(const FString& M){UE_LOG(LogTemp,Error,TEXT("WSAUTHOR %s"),*M);return false;}
template<class T,class F> static T* Node(UEdGraph* G,int X,int Y,F Init){
 FGraphNodeCreator<T> C(*G);T* N=C.CreateNode();Init(N);N->NodePosX=X;N->NodePosY=Y;C.Finalize();return N;}
static bool Save(UBlueprint* B){
 B->MarkPackageDirty();FKismetEditorUtilities::CompileBlueprint(B);
 if(B->Status==BS_Error)return Fail(B->GetName()+TEXT(" compile"));
 auto* P=B->GetOutermost();FSavePackageArgs A;A.TopLevelFlags=RF_Public|RF_Standalone;
 return UPackage::SavePackage(P,B,*FPackageName::LongPackageNameToFilename(P->GetName(),FPackageName::GetAssetPackageExtension()),A);}
static bool Make(J D){
 FString Path=S(D,TEXT("path")),Name=FPackageName::GetLongPackageAssetName(Path);if(FPackageName::DoesPackageExist(Path))return Fail(Path+TEXT(" already exists"));
 UPackage* P=CreatePackage(*Path);
 if(FindObject<UBlueprint>(P,*Name))return Fail(Path+TEXT(" already loaded"));
 bool Widget=D->HasField(TEXT("text"));UClass* Parent=Widget?UUserWidget::StaticClass():Cl(S(D,TEXT("parent")));if(!Parent)return Fail(TEXT("parent missing ")+Path);
 UBlueprint* B=FKismetEditorUtilities::CreateBlueprint(Parent,P,*Name,BPTYPE_Normal,Widget?UWidgetBlueprint::StaticClass():UBlueprint::StaticClass(),Widget?UWidgetBlueprintGeneratedClass::StaticClass():UBlueprintGeneratedClass::StaticClass());
 if(!B)return Fail(Path);FAssetRegistryModule::AssetCreated(B);
 if(Widget){
  auto* W=CastChecked<UWidgetBlueprint>(B);auto* C=W->WidgetTree->ConstructWidget<UCanvasPanel>();W->WidgetTree->RootWidget=C;
  auto* T=W->WidgetTree->ConstructWidget<UTextBlock>();T->SetText(FText::FromString(S(D,TEXT("text"))));T->SetShadowOffset(FVector2D(2,2));T->SetShadowColorAndOpacity(FLinearColor::Black);T->SetJustification(ETextJustify::Center);
  auto* L=C->AddChildToCanvas(T);L->SetAnchors(FAnchors(.5f,.19f));L->SetAlignment(FVector2D(.5f,0));L->SetPosition(FVector2D::ZeroVector);L->SetAutoSize(true);return Save(B);}
 if(D->HasField(TEXT("vars")))for(auto V:D->GetArrayField(TEXT("vars"))){
  J R=V->AsObject();FEdGraphPinType Ty;Ty.PinCategory=FName(*S(R,TEXT("type")));if(R->HasField(TEXT("class")))Ty.PinSubCategoryObject=Cl(S(R,TEXT("class")));
  if(!FBlueprintEditorUtils::AddMemberVariable(B,*S(R,TEXT("name")),Ty))return Fail(TEXT("var")); }
 if(D->HasField(TEXT("signals")))for(auto V:D->GetArrayField(TEXT("signals"))){
  J R=V->AsObject();auto* N=B->SimpleConstructionScript->CreateNode(UStaticMeshComponent::StaticClass(),*S(R,TEXT("name")));B->SimpleConstructionScript->AddNode(N);
  auto* M=CastChecked<UStaticMeshComponent>(N->ComponentTemplate);M->SetStaticMesh(LoadObject<UStaticMesh>(nullptr,TEXT("/Engine/BasicShapes/Cube.Cube")));
  auto* Mat=LoadObject<UMaterialInterface>(nullptr,*S(R,TEXT("mat")));if(!Mat)return Fail(S(R,TEXT("mat")));M->SetMaterial(0,Mat);
  M->SetRelativeLocation(FVector(0,0,145));M->SetRelativeScale3D(FVector(.16,R->GetNumberField(TEXT("width")),.12));M->SetCollisionEnabled(ECollisionEnabled::NoCollision);M->SetGenerateOverlapEvents(false);M->SetVisibility(false); }
 FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(B);
 for(auto GV:D->GetArrayField(TEXT("graphs"))){
  auto GJ=GV->AsObject();FString Override=S(GJ,TEXT("override"));UEdGraph* G=nullptr;TMap<FString,UEdGraphNode*> N;
  if(Override.Len()){
   G=FBlueprintEditorUtils::CreateNewGraph(B,*Override,UEdGraph::StaticClass(),UEdGraphSchema_K2::StaticClass());
   FBlueprintEditorUtils::AddFunctionGraph(B,G,false,Parent);
   for(UEdGraphNode* X:G->Nodes){if(X->IsA<UK2Node_FunctionEntry>())N.Add(TEXT("entry"),X);if(X->IsA<UK2Node_FunctionResult>())N.Add(TEXT("result"),X);}
   if(!N.Contains(TEXT("result")))return Fail(TEXT("no result"));N[TEXT("result")]->NodePosX=1000;
   for(UEdGraphNode* X:G->Nodes)for(auto* Pin:X->Pins)if(Pin->PinType.PinCategory==UEdGraphSchema_K2::PC_Exec)Pin->BreakAllPinLinks();
  }else G=FBlueprintEditorUtils::FindEventGraph(B);
  for(auto VV:GJ->GetArrayField(TEXT("nodes"))){
   J R=VV->AsObject();FString Id=S(R,TEXT("id")),Kind=S(R,TEXT("kind")),Fn=S(R,TEXT("fn"));int X=R->GetIntegerField(TEXT("x")),Y=R->GetIntegerField(TEXT("y"));UEdGraphNode* Z=nullptr;
   if(Kind==TEXT("event")){
    for(UEdGraphNode* Old:G->Nodes)if(auto* E=Cast<UK2Node_Event>(Old))if(E->EventReference.GetMemberName()==FName(*Fn)){Z=E;break;}
    if(!Z)Z=Node<UK2Node_Event>(G,X,Y,[&](auto* E){E->EventReference.SetExternalMember(*Fn,Parent);E->bOverrideFunction=true;});}
   if(Kind==TEXT("custom"))Z=Node<UK2Node_CustomEvent>(G,X,Y,[&](auto* E){E->CustomFunctionName=*Fn;});
   if(Kind==TEXT("branch"))Z=Node<UK2Node_IfThenElse>(G,X,Y,[](auto*){});
   if(Kind==TEXT("self"))Z=Node<UK2Node_Self>(G,X,Y,[](auto*){});
   if(Kind==TEXT("get"))Z=Node<UK2Node_VariableGet>(G,X,Y,[&](auto* E){E->VariableReference.SetSelfMember(*Fn);});
   if(Kind==TEXT("set"))Z=Node<UK2Node_VariableSet>(G,X,Y,[&](auto* E){E->VariableReference.SetSelfMember(*Fn);});
   if(Kind==TEXT("call")||Kind==TEXT("array")){
    UClass* C=Cl(S(R,TEXT("class")));auto* F=C?C->FindFunctionByName(*Fn):nullptr;if(!F)return Fail(TEXT("missing ")+Fn);
    if(Kind==TEXT("array"))Z=Node<UK2Node_CallArrayFunction>(G,X,Y,[&](auto* E){E->SetFromFunction(F);});else Z=Node<UK2Node_CallFunction>(G,X,Y,[&](auto* E){E->SetFromFunction(F);});}
   if(!Z)return Fail(Id);Z->NodePosX=X;Z->NodePosY=Y;N.Add(Id,Z);
   if(R->HasField(TEXT("defaults")))for(auto& KV:R->GetObjectField(TEXT("defaults"))->Values){
    auto* Pin=Z->FindPin(*KV.Key);if(!Pin)return Fail(Id+TEXT(".")+KV.Key);FString Val=KV.Value->AsString();
    if(Val.StartsWith(TEXT("@"))){auto* O=Cl(Val.Mid(1));if(!O)return Fail(Val);G->GetSchema()->TrySetDefaultObject(*Pin,O);}else G->GetSchema()->TrySetDefaultValue(*Pin,Val);}}
  auto PinFor=[&](FString Key,EEdGraphPinDirection Dir)->UEdGraphPin*{FString Id,Pn;Key.Split(TEXT("."),&Id,&Pn);auto** Ptr=N.Find(Id);return Ptr?(*Ptr)->FindPin(*Pn,Dir):nullptr;};
  for(auto E:GJ->GetArrayField(TEXT("links"))){auto Pair=E->AsArray();auto A=Pair[0]->AsString(),Dest=Pair[1]->AsString();auto* PA=PinFor(A,EGPD_Output);auto* PB=PinFor(Dest,EGPD_Input);
   if(!PA||!PB||!G->GetSchema()->TryCreateConnection(PA,PB)){
    for(auto& K:N){if(A.StartsWith(K.Key+TEXT("."))||Dest.StartsWith(K.Key+TEXT(".")))for(auto* Pin:K.Value->Pins)UE_LOG(LogTemp,Display,TEXT("WSPIN %s.%s"),*K.Key,*Pin->PinName.ToString());}
    return Fail(A+TEXT(" -> ")+Dest);}}
 }
 FBlueprintEditorUtils::MarkBlueprintAsStructurallyModified(B);return Save(B);}
static void Run(const TArray<FString>& Args){
 if(Args.Num()==1 && Args[0]==TEXT("RepairRaidTravel")){
  auto* BP=LoadObject<UBlueprint>(nullptr,TEXT("/Game/Levels/Testing/ALCT/WangshuRaid/BP_WangshuExtractionBay.BP_WangshuExtractionBay"));
  if(!BP){Fail(TEXT("Could not load extraction Blueprint"));return;}
  auto* G=FBlueprintEditorUtils::FindEventGraph(BP);UEdGraphNode *Entry=nullptr,*Name=nullptr,*Travel=nullptr;
  for(UEdGraphNode* N:G->Nodes){
   if(auto* E=Cast<UK2Node_CustomEvent>(N))if(E->CustomFunctionName==TEXT("NextRaid"))Entry=N;
   if(auto* F=Cast<UK2Node_CallFunction>(N)){
    if(F->FunctionReference.GetMemberName()==TEXT("GetCurrentLevelName"))Name=N;
    if(F->FunctionReference.GetMemberName()==TEXT("OpenLevel"))Travel=N;
   }
  }
  if(!Entry||!Name||!Travel){Fail(TEXT("Raid travel graph not found"));return;}
  BP->Modify();G->Modify();auto* Next=Entry->FindPinChecked(TEXT("then"));Next->BreakAllPinLinks();
  if(!G->GetSchema()->TryCreateConnection(Next,Name->FindPinChecked(TEXT("execute"))) ||
     !G->GetSchema()->TryCreateConnection(Name->FindPinChecked(TEXT("then")),Travel->FindPinChecked(TEXT("execute")))){Fail(TEXT("Failed to connect level lookup"));return;}
  FBlueprintEditorUtils::MarkBlueprintAsModified(BP);if(Save(BP))UE_LOG(LogTemp,Display,TEXT("WSEXIT travel graph repaired and compiled"));return;
 }
 if(Args.Num()!=1)return;FString Str;FFileHelper::LoadFileToString(Str,*Args[0]);J Spec;
 if(!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Str),Spec))return;
 for(auto V:Spec->GetArrayField(TEXT("assets")))if(!Make(V->AsObject()))return;
 FFileHelper::SaveStringToFile(TEXT("ok"),*(Args[0]+TEXT(".ok")));}
class FWSEdit:public IModuleInterface{TUniquePtr<FAutoConsoleCommand> Command;public:
 void StartupModule() override{Command=MakeUnique<FAutoConsoleCommand>(TEXT("WS.Author"),TEXT("Build standalone raid Blueprints"),FConsoleCommandWithArgsDelegate::CreateStatic(&Run));}
 void ShutdownModule() override{Command.Reset();}};
IMPLEMENT_MODULE(FWSEdit,WSEdit)
