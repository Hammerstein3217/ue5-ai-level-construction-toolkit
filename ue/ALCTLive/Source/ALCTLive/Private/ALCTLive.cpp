#include "LiveJson.h"
#include "LiveCapture.h"
#include "Editor.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Components/StaticMeshComponent.h"
#include "Components/LineBatchComponent.h"
#include "EngineUtils.h"
#include "LevelUtils.h"
#include "ScopedTransaction.h"
#include "Framework/Application/SlateApplication.h"
#include "Misc/SecureHash.h"
#include "Misc/Paths.h"
#include "Misc/PackageName.h"
#include "Modules/ModuleManager.h"
#include "UObject/UnrealType.h"
#include "UObject/UObjectGlobals.h"
#include "LiveMesh.h"

namespace Live
{
struct FChange
{
    TWeakObjectPtr<AActor> Actor;
    FTransform Before;
    FString After;
    bool Spawned=false;
};
struct FJournal
{
    FString World;
    TArray<FChange> Changes;
};
struct FWork
{
    Obj Request;
    FString Id;
    int32 Next=0;
    Values Done;
    double HighlightUntil=0;
    bool Strict=false;
    bool IsActive() const {return Request.IsValid();}
};

// All scene access runs on the editor thread. A request is bound to a specific
// live world and editing level. A map reload invalidates its journal and tokens.
class FBridge final : public IModuleInterface
{
    FString Root, Session, Epoch;
    TWeakObjectPtr<UWorld> LastWorld;
    TWeakObjectPtr<ULevel> LastLevel;
    TMap<TWeakObjectPtr<AActor>,uint64> Versions;
    TMap<FString,FJournal> History;
    FWork Work;
    TStrongObjectPtr<ULineBatchComponent> Outline;
    FTSTicker::FDelegateHandle TickHandle;
    double NextCheck=0, NextBeat=0;
    bool OwnEdit=false, Suspended=false, InTick=false;

    void Notice(UObject* Object)
    {
        if (OwnEdit || !Object || !LastWorld.IsValid()) return;
        AActor* A=Cast<AActor>(Object);
        if (!A) A=Object->GetTypedOuter<AActor>();
        if (A && A->GetWorld()==LastWorld.Get()) ++Versions.FindOrAdd(A);
    }
    void Changed(UObject* Object,FPropertyChangedEvent&) { Notice(Object); }
    void Transacted(UObject* Object,const FTransactionObjectEvent&) { Notice(Object); }

    static FString Key(AActor* A)
    {
        return A->GetActorGuid().ToString(EGuidFormats::Digits)+FString::Printf(TEXT("-%u"),A->GetUniqueID());
    }
    static bool Candidate(AActor* A)
    {
        return IsValid(A) && !A->IsActorBeingDestroyed() && A->GetActorGuid().IsValid() && !A->HasAnyFlags(RF_Transient);
    }
    static FString MeshPath(AActor* A)
    {
        if (auto* SM=Cast<AStaticMeshActor>(A))
            if (UStaticMesh* M=SM->GetStaticMeshComponent()->GetStaticMesh()) return M->GetPathName();
        if (auto* SK=Cast<ASkeletalMeshActor>(A))
            if (auto* M=SK->GetSkeletalMeshComponent()->GetSkinnedAsset()) return M->GetPathName();
        return FString();
    }
    FString Version(AActor* A) const
    {
        const FString Source=Epoch+Key(A)+A->GetPathName()+TEXT("|")+A->GetActorLabel(false)+
            TEXT("|")+A->GetFolderPath().ToString()+TEXT("|")+MeshPath(A)+
            TEXT("|")+LexToString(Versions.FindRef(A));
        FMD5 Hash;
        Hash.Update(reinterpret_cast<const uint8*>(*Source),Source.Len()*sizeof(TCHAR));
        const FTransform T=A->GetActorTransform();
        for (const FVector V : {T.GetTranslation(),T.GetScale3D(),T.GetRotation().Euler()})
            Hash.Update(reinterpret_cast<const uint8*>(&V),sizeof(V));
        uint8 Digest[16];
        Hash.Final(Digest);
        return BytesToHex(Digest,16);
    }
    static bool Selected(AActor* A)
    {
        if (A->IsSelectedInEditor()) return true;
        for (auto* C : A->GetComponents()) if (C && C->IsSelectedInEditor()) return true;
        return false;
    }
    static FString Restriction(AActor* A)
    {
        if (!A->GetRootComponent() || !A->IsEditable() || A->IsLockLocation() ||
            FLevelUtils::IsLevelLocked(A) || !FLevelUtils::IsLevelVisible(A->GetLevel())) return TEXT("locked");
        if (A->GetAttachParentActor() || A->IsChildActor()) return TEXT("attached");
        TArray<AActor*> Children;
        A->GetAttachedActors(Children);
        if (!Children.IsEmpty()) return TEXT("has attached actors");
        return {};
    }
    Obj Describe(AActor* A) const
    {
        Obj O=New();
        O->SetStringField(TEXT("id"),Key(A));
        O->SetStringField(TEXT("version"),Version(A));
        O->SetStringField(TEXT("label"),A->GetActorLabel(false));
        O->SetStringField(TEXT("class"),A->GetClass()->GetName());
        O->SetStringField(TEXT("folder"),A->GetFolderPath().ToString());
        O->SetStringField(TEXT("level"),A->GetLevel()->GetOutermost()->GetName());
        O->SetBoolField(TEXT("selected"),A->IsSelectedInEditor());
        O->SetStringField(TEXT("mesh"),MeshPath(A));
        SetVec(O,TEXT("at"),A->GetActorLocation());
        SetVec(O,TEXT("rpy"),A->GetActorRotation().Euler());
        SetVec(O,TEXT("scale"),A->GetActorScale3D());
        FVector C,E;
        A->GetActorBounds(false,C,E);
        SetVec(O,TEXT("min"),C-E);
        SetVec(O,TEXT("max"),C+E);
        return O;
    }
    Obj List(UWorld* World, const Obj& R)
    {
        bool Selected=false;
        R->TryGetBoolField(TEXT("selected"),Selected);
        const FString Filter=Str(R,TEXT("filter"));
        Values Found;
        for (TActorIterator<AActor> It(World);It;++It)
        {
            AActor* A=*It;
            if (!Candidate(A) || (Selected && !A->IsSelectedInEditor())) continue;
            if (!Filter.IsEmpty() && !A->GetActorLabel(false).Contains(Filter) &&
                !A->GetFolderPath().ToString().Contains(Filter) && !A->GetClass()->GetName().Contains(Filter)) continue;
            Append(Found,Describe(A));
        }
        Obj Reply=Result();
        Reply->SetArrayField(TEXT("actors"),Found);
        return Reply;
    }
    FString Guard(AActor* A, const FString& Expected, bool Strict=true) const
    {
        if (!Candidate(A) || A->GetWorld()!=LastWorld.Get()) return TEXT("missing actor");
        const FString Lock=Restriction(A);
        if (!Lock.IsEmpty()) return Lock;
        if (Expected.IsEmpty()) return TEXT("missing snapshot version");
        if (Strict && Selected(A)) return TEXT("selected");
        if (Strict && Expected!=Version(A)) return TEXT("actor changed since snapshot");
        return {};
    }
    static FString Busy()
    {
        if (GEditor->IsPlaySessionInProgress() || GEditor->PlayWorld) return TEXT("PIE/SIE");
        if (GEditor->IsTransactionActive() || GIsTransacting) return TEXT("editor transaction");
        if (FSlateApplication::IsInitialized())
        {
            auto& App=FSlateApplication::Get();
            if (App.IsDragDropping() || !App.GetPressedMouseButtons().IsEmpty()) return TEXT("drag");
            if (App.GetActiveModalWindow().IsValid()) return TEXT("modal dialog");
        }
        return {};
    }
    static AActor* Find(UWorld* World, const FString& Id)
    {
        if (Id.IsEmpty()) return nullptr;
        for (TActorIterator<AActor> It(World);It;++It)
            if (Candidate(*It) && Key(*It)==Id) return *It;
        return nullptr;
    }
    static bool Transform(const Obj& Op,FTransform& T)
    {
        FVector P=T.GetLocation(), R=T.Rotator().Euler(), S=T.GetScale3D();
        if (Op->HasField(TEXT("at")) && !ReadVec(Op,TEXT("at"),P)) return false;
        if (Op->HasField(TEXT("rpy")) && !ReadVec(Op,TEXT("rpy"),R,36000)) return false;
        if (Op->HasField(TEXT("scale")) && (!ReadVec(Op,TEXT("scale"),S,10000) || S.GetAbsMin()<0.0001)) return false;
        T=FTransform(Op->HasField(TEXT("rpy")) ? FRotator::MakeFromEuler(R).Quaternion() : T.GetRotation(),P,S);
        return true;
    }
    static bool Move(AActor* A,const FTransform& T)
    {
        A->Modify();
        A->GetRootComponent()->Modify();
        A->SetActorTransform(T,false,nullptr,ETeleportType::TeleportPhysics);
        A->PostEditMove(true);
        return A->GetActorTransform().Equals(T,0.001);
    }
    FString Edit(UWorld* World, const Obj& Op, Obj& Row, bool Preview)
    {
        if (!Op) return TEXT("expected an operation object");
        const FString Kind=Str(Op,TEXT("op"));
        const bool Spawn=Kind==TEXT("spawn");
        if (!Spawn && Kind!=TEXT("move")) return TEXT("only spawn and move are supported");
        AActor* A=nullptr;
        FChange Change;
        bool WasSelected=false, WasChanged=false;
        FTransform T=FTransform::Identity;
        UStaticMesh* Mesh=nullptr;
        FString Label;
        if (Spawn)
        {
            Label=Str(Op,TEXT("label"));
            if (Label.IsEmpty() || Label.Len()>96 || Label.Contains(TEXT("\n")) || Label.Contains(TEXT("/"))) return TEXT("invalid label");
            if (!World->GetCurrentLevel() || FLevelUtils::IsLevelLocked(World->GetCurrentLevel()) ||
                !FLevelUtils::IsLevelVisible(World->GetCurrentLevel())) return TEXT("editing level locked or hidden");
            FString Asset=Str(Op,TEXT("mesh"));
            if (!(Asset.StartsWith(TEXT("/Game/")) || Asset.StartsWith(TEXT("/Engine/BasicShapes/"))) ||
                !FPackageName::IsValidLongPackageName(Asset,true)) return TEXT("use a static mesh package path without .ObjectName");
            if (!Op->HasField(TEXT("at"))) return TEXT("spawn requires at");
            if (!FPackageName::DoesPackageExist(Asset)) return TEXT("mesh package not found");
            if (!Preview)
            {
                const FString Path=Asset+TEXT(".")+FPackageName::GetShortName(Asset);
                Mesh=LoadObject<UStaticMesh>(nullptr,*Path);
                if (!Mesh) return TEXT("not a static mesh");
            }
        }
        else
        {
            A=Find(World,Str(Op,TEXT("id")));
            const FString Expected=Str(Op,TEXT("version"));
            FString Error=Guard(A,Expected,Work.Strict);
            if (!Error.IsEmpty()) return Error;
            WasChanged=Expected!=Version(A);
            WasSelected=Selected(A);
            if (!Op->HasField(TEXT("at")) && !Op->HasField(TEXT("rpy")) && !Op->HasField(TEXT("scale"))) return TEXT("empty move");
            T=Change.Before=A->GetActorTransform();
        }
        if (!Transform(Op,T)) return TEXT("invalid transform");
        if (Preview) return {};
        TGuardValue<bool> ScopedOwn(OwnEdit,true);
        {
            FScopedTransaction Tx(NSLOCTEXT("ALCTLive","Edit","ALCT Live edit"));
            if (Spawn)
            {
                FActorSpawnParameters Params;
                Params.OverrideLevel=World->GetCurrentLevel();
                Params.ObjectFlags=RF_Transactional;
                Params.SpawnCollisionHandlingOverride=ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
                World->GetCurrentLevel()->Modify();
                auto* S=World->SpawnActor<AStaticMeshActor>(AStaticMeshActor::StaticClass(),T,Params);
                if (!S) return TEXT("spawn failed");
                A=S;
                A->Modify();
                S->GetStaticMeshComponent()->Modify();
                if (!S->GetStaticMeshComponent()->SetStaticMesh(Mesh))
                {
                    World->EditorDestroyActor(A,true);
                    return TEXT("mesh assignment failed");
                }
                A->SetActorLabel(Label);
                A->SetFolderPath(FName(*(TEXT("ALCTLive/")+Work.Id.Left(8))));
                A->PostEditMove(true);
                Change.Spawned=true;
            }
            else if (!Move(A,T))
            {
                Move(A,Change.Before);
                return TEXT("transform rejected");
            }
        }
        Change.Actor=A;
        Change.After=Version(A);
        FJournal& Journal=History.FindOrAdd(Work.Id);
        Journal.World=Epoch;
        Journal.Changes.Add(Change);
        Row=Describe(A);
        if (!Spawn)
        {
            Row->SetBoolField(TEXT("changed_since_read"),WasChanged);
            Row->SetBoolField(TEXT("was_selected"),WasSelected);
            SetVec(Row,TEXT("previous_at"),Change.Before.GetLocation());
            SetVec(Row,TEXT("previous_rpy"),Change.Before.GetRotation().Euler());
            SetVec(Row,TEXT("previous_scale"),Change.Before.GetScale3D());
        }
        return {};
    }
    FString Reverse(UWorld* World, const FString& Job, Obj& Row)
    {
        FJournal* J=History.Find(Job);
        if (!J || J->World!=Epoch || J->Changes.IsEmpty()) return TEXT("no remaining changes in this world session");
        FChange& Change=J->Changes.Last();
        AActor* A=Change.Actor.Get();
        FString Error=Guard(A,Change.After);
        if (!Error.IsEmpty()) return Error;
        TGuardValue<bool> ScopedOwn(OwnEdit,true);
        FScopedTransaction Tx(NSLOCTEXT("ALCTLive","Undo","ALCT Live selective undo"));
        Row=Describe(A);
        if (Change.Spawned)
        {
            A->Modify();
            if (!World->EditorDestroyActor(A,true)) return TEXT("cannot remove spawned actor");
        }
        else if (!Move(A,Change.Before)) return TEXT("cannot restore transform");
        J->Changes.Pop();
        if (J->Changes.IsEmpty()) History.Remove(Job);
        return {};
    }

    Obj Status(UWorld* World) const
    {
        Obj O=Result();
        O->SetStringField(TEXT("session"),Session);
        O->SetStringField(TEXT("world"),Epoch);
        O->SetStringField(TEXT("map"),World->GetOutermost()->GetName());
        O->SetStringField(TEXT("level"),World->GetCurrentLevel()->GetOutermost()->GetName());
        O->SetStringField(TEXT("busy"),Busy());
        O->SetBoolField(TEXT("paused"),Suspended);
        O->SetBoolField(TEXT("mesh_update"),true);
        O->SetStringField(TEXT("active"),Work.Id);
        O->SetNumberField(TEXT("processed"),Work.Next);
        O->SetNumberField(TEXT("time"),FDateTime::UtcNow().ToUnixTimestamp());
        return O;
    }
    void HideOutline()
    {
        if (Outline.IsValid())
        {
            Outline->UnregisterComponent();
            Outline.Reset();
            if (GEditor && !IsEngineExitRequested()) GEditor->RedrawLevelEditingViewports(false);
        }
    }
    void Cleanup(UWorld* World, bool, bool)
    {
        if (Outline.IsValid() && Outline->GetWorld()==World)
        {
            Outline->UnregisterComponent();
            Outline.Reset();
        }
    }
    // A separate transient batch avoids changing the user's selection or clearing
    // their debug lines. One lead-in per job, even for hundreds of actors.
    bool Highlight(UWorld* World, const Values& Ops)
    {
        if (Work.HighlightUntil==0)
        {
            TSet<FString> Targets;
            for (const auto& V : Ops)
                if (V->Type==EJson::Object && Str(V->AsObject(),TEXT("op"))==TEXT("move"))
                    Targets.Add(Str(V->AsObject(),TEXT("id")));
            Work.HighlightUntil=-1;
            if (Targets.IsEmpty()) return false;
            for (TActorIterator<AActor> It(World);It;++It)
            {
                AActor* A=*It;
                if (!Candidate(A) || !Targets.Contains(Key(A))) continue;
                if (!Outline.IsValid())
                {
                    Outline.Reset(NewObject<ULineBatchComponent>(GetTransientPackage(),NAME_None,RF_Transient));
                    Outline->SetHiddenInGame(true);
                    Outline->RegisterComponentWithWorld(World);
                }
                FVector C,E;
                A->GetActorBounds(false,C,E);
                Outline->DrawBox(C,E+FVector(4),FLinearColor(1.0f,0.24f,0.01f),-1.f,SDPG_Foreground,3.f);
            }
            if (Outline.IsValid())
            {
                GEditor->RedrawLevelEditingViewports(false);
                Work.HighlightUntil=FPlatformTime::Seconds()+1.25;
            }
        }
        if (FPlatformTime::Seconds()<Work.HighlightUntil) return true;
        HideOutline();
        return false;
    }
    void Finish(UWorld* World, Obj R)
    {
        if (Str(Work.Request,TEXT("cmd"))==TEXT("update-mesh"))
            IFileManager::Get().Delete(*(Root/(Work.Id+TEXT(".incoming"))),false,false,true);
        HideOutline();
        R->SetStringField(TEXT("job"),Work.Id);
        R->SetStringField(TEXT("session"),Session);
        R->SetStringField(TEXT("world"),Epoch);
        R->SetStringField(TEXT("map"),World->GetOutermost()->GetName());
        R->SetNumberField(TEXT("processed"),Work.Next);
        if (!Work.Done.IsEmpty())
        {
            Values Notices;
            for (const auto& Item : Work.Done)
            {
                const Obj& Change=Item->AsObject();
                bool SelectedBefore=false, ChangedBefore=false;
                Change->TryGetBoolField(TEXT("was_selected"),SelectedBefore);
                Change->TryGetBoolField(TEXT("changed_since_read"),ChangedBefore);
                if (SelectedBefore || ChangedBefore)
                    Notices.Add(MakeShared<FJsonValueString>(Str(Change,TEXT("label"))));
            }
            R->SetArrayField(TEXT("overlap"),Notices);
            R->SetArrayField(TEXT("changes"),Work.Done);
        }
        Publish(Root/(Work.Id+TEXT(".result")),R);
        Work=FWork();
        NextBeat=0;
    }
    void StartRequest()
    {
        TArray<FString> Files;
        IFileManager& FM=IFileManager::Get();
        FM.FindFiles(Files,*(Root/TEXT("*.request")),true,false);
        if (Files.IsEmpty()) return;
        Files.Sort();
        FString File=Files[0], Id=FPaths::GetBaseFilename(File);
        FGuid Parsed;
        if (!FGuid::ParseExact(Id,EGuidFormats::Digits,Parsed)) return;
        const FString Claimed=Root/(Id+TEXT(".running"));
        if (!FM.Move(*Claimed,*(Root/File),false,false,false,true)) return;
        Work.Id=Id;
        Work.Request=Read(Claimed);
        if (!Work.Request) Work.Request=New();
        Work.Request->TryGetBoolField(TEXT("strict"),Work.Strict);
    }
    void MeshJob(UWorld* World)
    {
        if (Work.HighlightUntil>FPlatformTime::Seconds()) return;
        const Obj R=Work.Request;
        const FString Name=Str(R,TEXT("package"));
        bool Preview=false;
        R->TryGetBoolField(TEXT("preview"),Preview);
        Values Affected, Ops;
        if (UPackage* P=FindPackage(nullptr,*Name))
        {
            for (TActorIterator<AActor> It(World);It;++It)
            {
                AActor* A=*It;
                if (!Candidate(A)) continue;
                for (UActorComponent* Component : A->GetComponents())
                {
                    UObject* Asset=nullptr;
                    if (auto* Static=Cast<UStaticMeshComponent>(Component)) Asset=Static->GetStaticMesh();
                    if (auto* Skin=Cast<USkinnedMeshComponent>(Component)) Asset=Skin->GetSkinnedAsset();
                    if (!Asset || Asset->GetOutermost()!=P) continue;
                    Obj Item=Describe(A);
                    Item->SetStringField(TEXT("component"),Component->GetName());
                    Append(Affected,Item);
                    Obj Marker=New();
                    Marker->SetStringField(TEXT("op"),TEXT("move"));
                    Marker->SetStringField(TEXT("id"),Key(A));
                    Append(Ops,Marker);
                }
            }
        }
        if (!Preview && Str(R,TEXT("before"))!=Str(R,TEXT("after")) && Highlight(World,Ops)) return;
        Obj Reply=UpdateMesh(R,Root,Work.Id,Affected);
        bool ChangedMesh=false;
        if (Reply->TryGetBoolField(TEXT("changed"),ChangedMesh) && ChangedMesh)
        {
            Work.Next=1;
            GEditor->RedrawLevelEditingViewports(false);
        }
        Finish(World,Reply);
    }
    void Pump(UWorld* World)
    {
        const Obj R=Work.Request;
        const FString Cmd=Str(R,TEXT("cmd"));
        double Until=0;
        if (Str(R,TEXT("session"))!=Session || !R->TryGetNumberField(TEXT("until"),Until) ||
            Until<FDateTime::UtcNow().ToUnixTimestamp() || FPaths::FileExists(Root/(Work.Id+TEXT(".cancel"))))
            return Finish(World,Result(TEXT("expired, cancelled or wrong session")));
        if (Cmd==TEXT("status")) return Finish(World,Status(World));
        if (Cmd==TEXT("pause") || Cmd==TEXT("resume"))
        {
            Suspended=Cmd==TEXT("pause");
            return Finish(World,Status(World));
        }
        if (Cmd==TEXT("list")) return Finish(World,List(World,R));
        if (Str(R,TEXT("world"))!=Epoch) return Finish(World,Result(TEXT("world or level changed, take a fresh snapshot")));
        if (Suspended) return Finish(World,Result(TEXT("paused")));
        if (!Busy().IsEmpty()) return;
        if (Cmd==TEXT("update-mesh")) return MeshJob(World);
        if (Cmd==TEXT("shot")) return Finish(World,Capture(World,R,Root/(Work.Id+TEXT(".png"))));
        const Values* Ops=nullptr;
        const bool Undo=Cmd==TEXT("undo");
        const bool Preview=Cmd==TEXT("preview");
        if (!Undo && ((!Preview && Cmd!=TEXT("apply")) || !R->TryGetArrayField(TEXT("ops"),Ops) ||
            Ops->IsEmpty() || Ops->Num()>512)) return Finish(World,Result(TEXT("invalid command or operations")));
        const FString Target=Str(R,TEXT("job"));
        if (!Undo && !Preview && Work.Next==0 && Highlight(World,*Ops)) return;
        const double End=FPlatformTime::Seconds()+0.003;
        for (int32 N=0;N<4;++N)
        {
            Obj Row;
            const FString Error=Undo ? Reverse(World,Target,Row) :
                Edit(World,(*Ops)[Work.Next]->Type==EJson::Object ? (*Ops)[Work.Next]->AsObject() : Obj(),Row,Preview);
            if (!Error.IsEmpty())
            {
                Obj Failure=Result(Error);
                Failure->SetNumberField(TEXT("failed_index"),Work.Next);
                return Finish(World,Failure);
            }
            if (Row) Append(Work.Done,Row);
            ++Work.Next;
            if (!Preview) GEditor->RedrawLevelEditingViewports(false);
            if (Undo ? !History.Contains(Target) : Work.Next>=Ops->Num()) return Finish(World,Result());
            if (FPlatformTime::Seconds()>=End || !Busy().IsEmpty()) return;
        }
    }
    bool Tick(float)
    {
        if (InTick || !GEditor || IsEngineExitRequested() || IsGarbageCollecting() || UE::IsSavingPackage()) return true;
        TGuardValue<bool> Active(InTick,true);
        const double Now=FPlatformTime::Seconds();
        if (!Work.IsActive() && Now<NextCheck) return true;
        UWorld* World=GEditor->GetEditorWorldContext(false).World();
        if (!World || World->WorldType!=EWorldType::Editor || !World->GetCurrentLevel() || World->bIsTearingDown) return true;
        if (World!=LastWorld.Get() || World->GetCurrentLevel()!=LastLevel.Get())
        {
            LastWorld=World;
            LastLevel=World->GetCurrentLevel();
            Epoch=Guid();
            History.Reset();
            Versions.Reset();
            NextBeat=0;
        }
        if (Now>=NextBeat)
        {
            Publish(Root/TEXT("state.json"),Status(World));
            NextBeat=Now+0.75;
        }
        if (!Work.IsActive())
        {
            StartRequest();
            NextCheck=Now+0.08;
        }
        if (Work.IsActive()) Pump(World);
        return true;
    }
public:
    void StartupModule() override
    {
        if (!GIsEditor || IsRunningCommandlet() || FParse::Param(FCommandLine::Get(),TEXT("NoALCTLive"))) return;
        Session=FString::Printf(TEXT("%u-"),FPlatformProcess::GetCurrentProcessId())+Guid();
        Root=FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir()/TEXT("ALCTLive")/Session);
        IFileManager::Get().MakeDirectory(*Root,true);
        FWorldDelegates::OnWorldCleanup.AddRaw(this,&FBridge::Cleanup);
        FCoreUObjectDelegates::OnObjectPropertyChanged.AddRaw(this,&FBridge::Changed);
        FCoreUObjectDelegates::OnObjectTransacted.AddRaw(this,&FBridge::Transacted);
        TickHandle=FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateRaw(this,&FBridge::Tick));
    }
    void ShutdownModule() override
    {
        HideOutline();
        FWorldDelegates::OnWorldCleanup.RemoveAll(this);
        FCoreUObjectDelegates::OnObjectPropertyChanged.RemoveAll(this);
        FCoreUObjectDelegates::OnObjectTransacted.RemoveAll(this);
        if (TickHandle.IsValid()) FTSTicker::GetCoreTicker().RemoveTicker(TickHandle);
        if (!Root.IsEmpty()) IFileManager::Get().Delete(*(Root/TEXT("state.json")),false,true,true);
    }
};
}
IMPLEMENT_MODULE(Live::FBridge, ALCTLive)
