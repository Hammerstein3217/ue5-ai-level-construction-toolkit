#include "ALCTEditorProbe.h"

#include "Editor.h"
#include "Engine/TargetPoint.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Landscape.h"
#include "LandscapeEdit.h"
#include "LandscapeEditLayer.h"
#include "Misc/PackageName.h"
#include "Modules/ModuleManager.h"
#include "ScopedTransaction.h"

IMPLEMENT_MODULE(FDefaultModuleImpl, ALCTEditor)

FALCTProbeResult UALCTEditorProbe::ProbeTransientWorld()
{
    FALCTProbeResult Result;
    UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
    if (!World || !FPackageName::IsTempPackage(World->GetPackage()->GetName()) ||
        World->IsPartitionedWorld() || TActorIterator<ALandscapeProxy>(World))
    {
        Result.LandscapeStatus = TEXT("requires_empty_transient_editor_world");
        return Result;
    }

    ATargetPoint* Marker = World->SpawnActor<ATargetPoint>();
    Marker->SetFlags(RF_Transactional);
    const FName UndoMarker(TEXT("alct_probe_undo"));
    {
        const FScopedTransaction Transaction(NSLOCTEXT("ALCT", "UndoProbe", "ALCT undo probe"));
        Marker->Modify();
        Marker->Tags.Add(UndoMarker);
        Result.bUndoRestoredActor = Transaction.IsOutstanding();
    }
    Result.bUndoRestoredActor = Result.bUndoRestoredActor &&
        GEditor->UndoTransaction(false) && !Marker->Tags.Contains(UndoMarker);
    Marker->Destroy();

    constexpr int32 Quads = 7;
    constexpr uint16 Flat = 32768;
    constexpr uint16 Raised = Flat + 192;
    constexpr int32 Sample = 3;
    ALandscape* Landscape = World->SpawnActor<ALandscape>();
    Landscape->SetActorScale3D(FVector(100));
    TMap<FGuid, TArray<uint16>> Heights;
    Heights.FindOrAdd(FGuid()).Init(Flat, (Quads + 1) * (Quads + 1));
    TMap<FGuid, TArray<FLandscapeImportLayerInfo>> Materials;
    Materials.FindOrAdd(FGuid());
    Landscape->Import(FGuid::NewGuid(), 0, 0, Quads, Quads, 1, Quads, Heights, TEXT(""),
        Materials, ELandscapeImportAlphamapType::Additive, {});

    ULandscapeInfo* Info = Landscape->GetLandscapeInfo();
    const ULandscapeEditLayerBase* Base = Landscape->GetEditLayerConst(0);
    if (!Info || !Base)
    {
        Result.LandscapeStatus = TEXT("base_layer_missing");
        return Result;
    }
    const FGuid BaseGuid = Base->GetGuid();
    const int32 EditIndex = Landscape->CreateLayer(TEXT("ALCT_Probe"));
    const ULandscapeEditLayerBase* Edit = Landscape->GetEditLayerConst(EditIndex);
    if (!Edit || Edit->GetGuid() == BaseGuid)
    {
        Result.LandscapeStatus = TEXT("alct_layer_missing");
        return Result;
    }
    const FGuid EditGuid = Edit->GetGuid();
    const auto Read = [Info, Sample](const FGuid& Guid)
    {
        FLandscapeEditDataInterface Access(Info, Guid, false);
        uint16 Value = 0;
        Access.GetHeightDataFast(Sample, Sample, Sample, Sample, &Value, 1);
        return Value;
    };
    const uint16 BaseBefore = Read(BaseGuid);
    {
        FLandscapeEditDataInterface Access(Info, EditGuid, false);
        Access.SetHeightData(Sample, Sample, Sample, Sample, &Raised, 1, false,
            nullptr, nullptr, nullptr, false, nullptr, nullptr, false, false, false);
    }
    Result.bLayerWriteReadback = Read(EditGuid) == Raised;
    Result.bBaseLayerPreserved = BaseBefore == Flat && Read(BaseGuid) == BaseBefore;
    Result.LandscapeStatus = Result.bLayerWriteReadback && Result.bBaseLayerPreserved
        ? TEXT("source_layers_verified") : TEXT("unexpected_height_samples");
    return Result;
}
