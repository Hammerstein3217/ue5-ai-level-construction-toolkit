#include "ALCTTerrain.h"

#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Components/SplineComponent.h"
#include "Editor.h"
#include "Engine/StaticMesh.h"
#include "Engine/Texture2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Landscape.h"
#include "LandscapeComponent.h"
#include "LandscapeEdit.h"
#include "LandscapeEditLayer.h"
#include "LandscapeHeightfieldCollisionComponent.h"
#include "Misc/Base64.h"
#include "Misc/PackageName.h"
#include "Misc/SecureHash.h"

namespace
{
constexpr int32 QuadsPerComponent = 63;
constexpr double VerticalScale = 128.0;
const FName TerrainLayer(TEXT("ALCT_Terrain"));
const FName ManualLayer(TEXT("ALCT_Manual"));
const FName TerrainTag(TEXT("alct:base:terrain"));
const FName RoadSpline(TEXT("ALCT_RoadCenterline"));

FString EncodeR16(const TArray<uint16>& Samples)
{
    return FBase64::Encode(reinterpret_cast<const uint8*>(Samples.GetData()), Samples.Num() * sizeof(uint16));
}

bool IsSandbox(const UWorld* World)
{
    return IsRunningCommandlet() && World && !World->IsPartitionedWorld() &&
        FPackageName::IsTempPackage(World->GetPackage()->GetName());
}

bool IsValidGrid(FIntPoint Quads, double CellCm, const TArray<int32>& Samples)
{
    return Quads.X >= 63 && Quads.X <= 504 && Quads.X % QuadsPerComponent == 0 &&
        Quads.Y >= 63 && Quads.Y <= 504 && Quads.Y % QuadsPerComponent == 0 &&
        FMath::IsFinite(CellCm) && CellCm >= 25 && CellCm <= 1000 &&
        Samples.Num() == (Quads.X + 1) * (Quads.Y + 1) &&
        !Samples.ContainsByPredicate([](int32 Value) { return Value < 0 || Value > 65535; });
}

bool ReadGrid(ALandscape* Terrain, FIntPoint Quads, const FVector& Origin, double CellCm,
    const TArray<int32>& Samples, FGuid& LayerGuid, TArray<uint16>& Source,
    TArray<uint16>& Combined, FString& Error, TArray<uint16>* Manual = nullptr)
{
    if (!Terrain || !Terrain->ActorHasTag(TerrainTag) || Terrain->GetWorld()->IsPartitionedWorld() ||
        !IsValidGrid(Quads, CellCm, Samples) ||
        !Terrain->GetActorLocation().Equals(Origin, 0.01) ||
        !Terrain->GetActorRotation().IsNearlyZero() ||
        !Terrain->GetActorScale3D().Equals(FVector(CellCm, CellCm, VerticalScale), 0.01))
    {
        Error = TEXT("Landscape identity, grid or transform differs from plan.");
        return false;
    }

    ULandscapeInfo* Info = Terrain->GetLandscapeInfo();
    FIntRect Extent;
    const TArray<const ULandscapeEditLayerBase*> Layers = Terrain->GetEditLayersConst();
    if (!Info || !Info->GetLandscapeExtent(Extent) || Extent.Min != FIntPoint::ZeroValue ||
        Extent.Max != Quads || Layers.Num() != (Manual ? 2 : 1) || Layers[0]->GetName() != TerrainLayer ||
        !Layers[0]->GetGuid().IsValid())
    {
        Error = TEXT("Expected one ALCT-owned edit layer and the planned landscape extent.");
        return false;
    }

    LayerGuid = Layers[0]->GetGuid();
    Source.SetNumZeroed(Samples.Num());
    Combined.SetNumZeroed(Samples.Num());
    FLandscapeEditDataInterface Layer(Info, LayerGuid, false);
    FLandscapeEditDataInterface Final(Info, FGuid(), false);
    Layer.GetHeightDataFast(0, 0, Quads.X, Quads.Y, Source.GetData(), Quads.X + 1);
    Final.GetHeightDataFast(0, 0, Quads.X, Quads.Y, Combined.GetData(), Quads.X + 1);
    if (Manual)
    {
        if (Layers[1]->GetName() != ManualLayer || !Layers[1]->GetGuid().IsValid())
        {
            Error = TEXT("Expected ALCT_Manual above the generated Landscape layer.");
            return false;
        }
        for (int32 Index = 0; Index < Layers.Num(); ++Index)
        {
            const auto* EditLayer = Layers[Index];
            if (EditLayer->GetClass() != ULandscapeEditLayer::StaticClass() || !EditLayer->IsVisible() ||
                EditLayer->GetAlphaForTargetType(ELandscapeToolTargetType::Heightmap) != 1.0f ||
                !Terrain->GetBrushesForLayer(Index).IsEmpty())
            {
                Error = TEXT("The managed Landscape needs two visible sculpt layers at full height opacity without blueprint brushes.");
                return false;
            }
        }
        Manual->SetNumZeroed(Samples.Num());
        FLandscapeEditDataInterface HandEdits(Info, Layers[1]->GetGuid(), false);
        HandEdits.GetHeightDataFast(0, 0, Quads.X, Quads.Y, Manual->GetData(), Quads.X + 1);
    }
    return true;
}

bool LayeredSamples(ALandscape* Terrain, FIntPoint Quads, const FVector& Origin, double CellCm,
    const TArray<int32>& Expected, const TArray<int32>& Proposed, FGuid& LayerGuid,
    TArray<uint16>& Source, TArray<int32>& Final, FALCTTerrainResult& Result)
{
    TArray<uint16> Combined;
    TArray<uint16> Manual;
    if (!IsValidGrid(Quads, CellCm, Proposed) ||
        !ReadGrid(Terrain, Quads, Origin, CellCm, Expected, LayerGuid, Source, Combined, Result.Error, &Manual))
    {
        if (Result.Error.IsEmpty())
        {
            Result.Error = TEXT("The proposed 16-bit height grid does not match the Landscape.");
        }
        return false;
    }
    Final.SetNumUninitialized(Expected.Num());
    for (int32 Index = 0; Index < Final.Num(); ++Index)
    {
        const int32 Offset = int32(Manual[Index]) - 32768;
        const int32 Before = int32(Source[Index]) + Offset;
        const int32 After = Proposed[Index] + Offset;
        if (Source[Index] != Expected[Index] || FMath::Clamp(Before, 0, 65535) != Combined[Index])
        {
            Result.Error = FString::Printf(TEXT("Landscape sample %d differs from its owned source or composed edit layers. Save the sculpt layer before rebuilding."), Index);
            return false;
        }
        const bool bChanged = Proposed[Index] != Expected[Index];
        if (bChanged && (After < 0 || After > 65535))
        {
            Result.Error = TEXT("The generated change plus manual sculpting exceeds the 16-bit height range.");
            return false;
        }
        Final[Index] = FMath::Clamp(After, 0, 65535);
        Result.ManualVertices += Offset != 0;
        Result.OverlapVertices += bChanged && Offset != 0;
    }
    uint8 Hash[20];
    FSHA1::HashBuffer(Manual.GetData(), Manual.Num() * sizeof(uint16), Hash);
    Result.ManualSha1 = BytesToHex(Hash, UE_ARRAY_COUNT(Hash));
    return true;
}

bool UpdateFinalComponent(ULandscapeComponent* Component, FIntPoint Quads, double CellCm,
    const TArray<int32>& Samples, TSet<UTexture2D*>& Textures)
{
    const FIntPoint Start = Component->GetSectionBase();
    const int32 Stride = Quads.X + 1;
    const auto Sample = [&](double X, double Y)
    {
        X = FMath::Clamp(X, 0.0, static_cast<double>(Quads.X));
        Y = FMath::Clamp(Y, 0.0, static_cast<double>(Quads.Y));
        const int32 IX = FMath::Min(FMath::FloorToInt32(X), Quads.X - 1);
        const int32 IY = FMath::Min(FMath::FloorToInt32(Y), Quads.Y - 1);
        const int32 I = IY * Stride + IX;
        const double Lower = FMath::Lerp(static_cast<double>(Samples[I]),
            static_cast<double>(Samples[I + 1]), X - IX);
        const double Upper = FMath::Lerp(static_cast<double>(Samples[I + Stride]),
            static_cast<double>(Samples[I + Stride + 1]), X - IX);
        return FMath::Lerp(Lower, Upper, Y - IY);
    };

    // Keep the shared texture atlas and UV bias, which also locate the source
    // edit-layer tiles on 5.8. The sole owned layer is the final height input.
    UTexture2D* Texture = Component->GetHeightmap();
    if (!Texture || !Texture->Source.IsValid() || Texture->Source.GetFormat() != TSF_BGRA8)
    {
        return false;
    }
    if (!Textures.Contains(Texture))
    {
        Texture->Modify();
        Textures.Add(Texture);
    }
    const int32 SizeX = Texture->Source.GetSizeX();
    const int32 SizeY = Texture->Source.GetSizeY();
    const int32 OffsetX = FMath::RoundToInt(Component->HeightmapScaleBias.Z * SizeX);
    const int32 OffsetY = FMath::RoundToInt(Component->HeightmapScaleBias.W * SizeY);
    for (int32 Mip = 0; Mip < Texture->Source.GetNumMips(); ++Mip)
    {
        const int32 Vertices = (QuadsPerComponent + 1) >> Mip;
        if (Vertices < 2)
        {
            break;
        }
        const int32 MipX = OffsetX >> Mip;
        const int32 MipY = OffsetY >> Mip;
        const int32 Pitch = SizeX >> Mip;
        if (MipX < 0 || MipY < 0 || MipX + Vertices > Pitch || MipY + Vertices > (SizeY >> Mip))
        {
            return false;
        }
        FColor* Texels = reinterpret_cast<FColor*>(Texture->Source.LockMip(Mip));
        if (!Texels)
        {
            return false;
        }
        const double Spacing = static_cast<double>(QuadsPerComponent) / (Vertices - 1);
        for (int32 J = 0; J < Vertices; ++J)
        {
            for (int32 I = 0; I < Vertices; ++I)
            {
                const double X = Start.X + I * Spacing;
                const double Y = Start.Y + J * Spacing;
                const int32 Height = FMath::RoundToInt(Sample(X, Y));
                const double DX = (Sample(X + 1, Y) - Sample(X - 1, Y)) /
                    (CellCm * ((X == 0 || X == Quads.X) ? 1 : 2));
                const double DY = (Sample(X, Y + 1) - Sample(X, Y - 1)) /
                    (CellCm * ((Y == 0 || Y == Quads.Y) ? 1 : 2));
                const FVector Normal = FVector(-DX, -DY, 1).GetSafeNormal();
                Texels[(MipY + J) * Pitch + MipX + I] = FColor(
                    static_cast<uint8>(Height >> 8), static_cast<uint8>(Height & 255),
                    static_cast<uint8>(FMath::RoundToInt(127.5 * (Normal.X + 1))),
                    static_cast<uint8>(FMath::RoundToInt(127.5 * (Normal.Y + 1))));
            }
        }
        Texture->Source.UnlockMip(Mip);
    }
    return true;
}
}

ALandscape* UALCTTerrain::CreateTerrain(FIntPoint Quads, FVector Origin, double CellCm,
    const TArray<int32>& Samples, UMaterialInterface* Material)
{
    UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
    if (!IsSandbox(World) || Origin.ContainsNaN() ||
        !IsValidGrid(Quads, CellCm, Samples) || TActorIterator<ALandscapeProxy>(World))
    {
        return nullptr;
    }
    ALandscape* Terrain = World->SpawnActor<ALandscape>(Origin, FRotator::ZeroRotator);
    if (!Terrain)
    {
        return nullptr;
    }
    Terrain->SetActorScale3D(FVector(CellCm, CellCm, VerticalScale));
    Terrain->LandscapeMaterial = Material;

    TMap<FGuid, TArray<uint16>> Heights;
    TArray<uint16>& Imported = Heights.Add(FGuid());
    Imported.Reserve(Samples.Num());
    for (const int32 Sample : Samples)
    {
        Imported.Add(static_cast<uint16>(Sample));
    }
    TMap<FGuid, TArray<FLandscapeImportLayerInfo>> Materials;
    Materials.FindOrAdd(FGuid());
    Terrain->Import(FGuid::NewGuid(), 0, 0, Quads.X, Quads.Y, 1, QuadsPerComponent,
        Heights, TEXT(""), Materials, ELandscapeImportAlphamapType::Additive, {});
    ULandscapeEditLayerBase* Layer = Terrain->GetEditLayer(0);
    if (!Layer)
    {
        return nullptr;
    }
    Layer->SetName(TerrainLayer, true);
    Terrain->Tags.Add(TerrainTag);
    return Terrain;
}

ALandscape* UALCTTerrain::CreateLayeredTerrain(FIntPoint Quads, FVector Origin, double CellCm,
    const TArray<int32>& Samples, UMaterialInterface* Material)
{
    ALandscape* Terrain = CreateTerrain(Quads, Origin, CellCm, Samples, Material);
    if (!Terrain)
    {
        return nullptr;
    }
    const int32 Index = Terrain->CreateLayer(ManualLayer);
    if (Index != 1)
    {
        return nullptr;
    }
    Terrain->GetEditLayer(0)->SetLocked(true, true);
    Terrain->SetSelectedEditLayerIndex(Index);
    return Terrain;
}

FALCTTerrainSnapshot UALCTTerrain::ExportHeightmap(ALandscape* Terrain)
{
    FALCTTerrainSnapshot Result;
    if (!Terrain || Terrain->GetWorld()->IsPartitionedWorld())
    {
        Result.Error = TEXT("Select a single Landscape in a non-partitioned level.");
        return Result;
    }
    ULandscapeInfo* Info = Terrain->GetLandscapeInfo();
    FIntRect Extent;
    const FVector Scale = Terrain->GetActorScale3D();
    if (!Info || !Info->GetLandscapeExtent(Extent) || !Info->AreAllComponentsRegistered() ||
        !Terrain->GetActorRotation().IsNearlyZero() || !FMath::IsNearlyEqual(Scale.X, Scale.Y, .0001) ||
        !FMath::IsFinite(Scale.Z) || Scale.Z <= 0)
    {
        Result.Error = TEXT("Landscape must be fully loaded, axis-aligned, and have a uniform XY sample spacing.");
        return Result;
    }
    const FIntPoint Quads = Extent.Size();
    if (Quads.X < 63 || Quads.X > 504 || Quads.Y < 63 || Quads.Y > 504 ||
        Quads.X % QuadsPerComponent || Quads.Y % QuadsPerComponent ||
        !FMath::IsFinite(Scale.X) || Scale.X < 25 || Scale.X > 1000)
    {
        Result.Error = TEXT("Landscape must have 63–504 quads per axis in multiples of 63 and 25–1000 cm XY spacing.");
        return Result;
    }
    Result.Quads = Quads;
    Result.CellCm = Scale.X;
    Result.Origin = Terrain->GetActorTransform().TransformPosition(FVector(Extent.Min.X, Extent.Min.Y, 0));
    const int32 Count = (Quads.X + 1) * (Quads.Y + 1);
    TArray<uint16> Managed;
    if (Terrain->ActorHasTag(TerrainTag))
    {
        TArray<int32> Grid;
        Grid.Init(32768, Count);
        FGuid LayerGuid;
        TArray<uint16> Combined;
        TArray<uint16> Manual;
        const bool bLayered = Terrain->GetEditLayersConst().Num() != 1;
        if (!ReadGrid(Terrain, Quads, Result.Origin, Scale.X, Grid, LayerGuid, Managed, Combined,
            Result.Error, bLayered ? &Manual : nullptr))
        {
            return Result;
        }
        for (int32 Index = 0; Index < Count; ++Index)
        {
            const int32 Offset = bLayered ? int32(Manual[Index]) - 32768 : 0;
            if (Combined[Index] != FMath::Clamp(int32(Managed[Index]) + Offset, 0, 65535))
            {
                Result.Error = TEXT("Saved combined heights differ from the stored edit layers. Save the finished sculpt in UE and read it again.");
                return Result;
            }
        }
        Result.SourceMode = bLayered ? TEXT("alct_layers") : TEXT("alct_single_layer");
        if (bLayered)
        {
            Result.ManualR16 = EncodeR16(Manual);
        }
    }
    else
    {
        Managed.SetNumZeroed(Count);
        FLandscapeEditDataInterface Final(Info, FGuid(), false);
        Final.GetHeightDataFast(Extent.Min.X, Extent.Min.Y, Extent.Max.X, Extent.Max.Y, Managed.GetData(), Quads.X+1);
        for (uint16& Value : Managed)
        {
            const double HeightCm = (int32(Value)-32768) * Scale.Z / VerticalScale;
            if (HeightCm < -32768 || HeightCm > 32767)
            {
                Result.Error = TEXT("Landscape height range exceeds the ALCT centimeter grid.");
                return Result;
            }
            const int32 Quantized = FMath::RoundToInt(HeightCm);
            Result.MaxQuantizationErrorCm = FMath::Max(Result.MaxQuantizationErrorCm, FMath::Abs(HeightCm-Quantized));
            Value = static_cast<uint16>(Quantized+32768);
        }
        Result.SourceMode = TEXT("landscape_composite");
    }
    Result.ManagedR16 = EncodeR16(Managed);
    return Result;
}

namespace
{
void WriteRegions(ALandscape* Terrain, FIntPoint Quads, double CellCm, const FGuid& LayerGuid,
    const TArray<uint16>& Source, const TArray<int32>& Samples, const TArray<int32>& Combined,
    FALCTTerrainResult& Result)
{
    const int32 Stride = Quads.X + 1;
    TMap<FIntPoint, FIntRect> Regions;
    for (int32 Y = 0; Y <= Quads.Y; ++Y)
    {
        for (int32 X = 0; X <= Quads.X; ++X)
        {
            const int32 Index = Y * Stride + X;
            if (Source[Index] != Samples[Index])
            {
                ++Result.ChangedVertices;
                const FIntPoint Tile(FMath::Min(X, Quads.X - 1) / QuadsPerComponent,
                    FMath::Min(Y, Quads.Y - 1) / QuadsPerComponent);
                FIntRect& Rect = Regions.FindOrAdd(Tile, FIntRect(X, Y, X, Y));
                Rect.Min = Rect.Min.ComponentMin(FIntPoint(X, Y));
                Rect.Max = Rect.Max.ComponentMax(FIntPoint(X, Y));
            }
        }
    }

    ULandscapeInfo* Info = Terrain->GetLandscapeInfo();
    TSet<ULandscapeComponent*> Affected;
    for (const auto& Entry : Regions)
    {
        FIntRect Rect = Entry.Value;
        // Include neighboring heights so the normal calculation spans the edited area.
        Rect.Min = (Rect.Min - FIntPoint(1, 1)).ComponentMax(FIntPoint::ZeroValue);
        Rect.Max = (Rect.Max + FIntPoint(1, 1)).ComponentMin(Quads);
        const int32 Width = Rect.Width() + 1;
        TArray<uint16> Region;
        Region.Reserve(Width * (Rect.Height() + 1));
        for (int32 Y = Rect.Min.Y; Y <= Rect.Max.Y; ++Y)
        {
            for (int32 X = Rect.Min.X; X <= Rect.Max.X; ++X)
            {
                Region.Add(static_cast<uint16>(Samples[Y * Stride + X]));
            }
        }
        {
            FLandscapeEditDataInterface Layer(Info, LayerGuid, false);
            Layer.SetHeightData(Rect.Min.X, Rect.Min.Y, Rect.Max.X, Rect.Max.Y,
                Region.GetData(), Width, true);
        }
        Info->GetComponentsInRegion(Rect.Min.X, Rect.Min.Y, Rect.Max.X, Rect.Max.Y, Affected);
        ++Result.WrittenRegions;
    }
    TSet<UTexture2D*> Textures;
    for (ULandscapeComponent* Component : Affected)
    {
        if (!UpdateFinalComponent(Component, Quads, CellCm, Combined, Textures))
        {
            Result.Error = TEXT("Could not regenerate the owned Landscape heightmap tile.");
            return;
        }
    }
    for (UTexture2D* Texture : Textures)
    {
        Texture->PostEditChange();
        Texture->MarkPackageDirty();
    }
    for (ULandscapeComponent* Component : Affected)
    {
        Component->UpdateCollisionData(false);
        ULandscapeHeightfieldCollisionComponent* Collision = Component->GetCollisionComponent();
        if (!Collision)
        {
            Result.Error = TEXT("Could not regenerate the Landscape collision component.");
            return;
        }
        Collision->RecreateCollision();
        Component->MarkRenderStateDirty();
        ++Result.UpdatedComponents;
    }
}
}

FALCTTerrainResult UALCTTerrain::UpdateTerrain(ALandscape* Terrain, FIntPoint Quads,
    FVector Origin, double CellCm, const TArray<int32>& Samples)
{
    FALCTTerrainResult Result;
    FGuid LayerGuid;
    TArray<uint16> Source;
    TArray<uint16> Combined;
    if (!Terrain || !IsSandbox(Terrain->GetWorld()))
    {
        Result.Error = TEXT("Landscape writes require an isolated temporary editor world.");
    }
    else if (ReadGrid(Terrain, Quads, Origin, CellCm, Samples, LayerGuid, Source, Combined, Result.Error))
    {
        if (Source != Combined)
        {
            Result.Error = TEXT("Stored landscape source and combined heights differ.");
        }
        else
        {
            WriteRegions(Terrain, Quads, CellCm, LayerGuid, Source, Samples, Samples, Result);
        }
    }
    return Result;
}

FALCTTerrainResult UALCTTerrain::RestoreManualHeightmap(ALandscape* Terrain, FIntPoint Quads,
    FVector Origin, double CellCm, const TArray<int32>& Managed, const TArray<int32>& Manual)
{
    FALCTTerrainResult Result;
    if (!Terrain || !IsSandbox(Terrain->GetWorld()) || !IsValidGrid(Quads, CellCm, Manual))
    {
        Result.Error = TEXT("Restoring manual samples requires a new isolated ALCT Landscape and a matching R16 grid.");
        return Result;
    }
    FGuid LayerGuid;
    TArray<uint16> Source, Combined, BlankManual;
    if (!ReadGrid(Terrain, Quads, Origin, CellCm, Managed, LayerGuid, Source, Combined, Result.Error, &BlankManual))
    {
        return Result;
    }
    TArray<int32> Final;
    Final.Reserve(Managed.Num());
    for (int32 Index = 0; Index < Managed.Num(); ++Index)
    {
        if (BlankManual[Index] != 32768 || Source[Index] != Managed[Index] || Combined[Index] != Managed[Index])
        {
            Result.Error = TEXT("The target already has sculpting or the managed height grid differs. Existing edits were retained.");
            return Result;
        }
        Final.Add(FMath::Clamp(Managed[Index]+Manual[Index]-32768,0,65535));
    }
    WriteRegions(Terrain, Quads, CellCm, Terrain->GetEditLayerConst(1)->GetGuid(), BlankManual, Manual, Final, Result);
    return Result;
}

FALCTTerrainResult UALCTTerrain::UpdateLayeredTerrain(ALandscape* Terrain, FIntPoint Quads,
    FVector Origin, double CellCm, const TArray<int32>& Expected, const TArray<int32>& Proposed)
{
    FALCTTerrainResult Result;
    FGuid LayerGuid;
    TArray<uint16> Source;
    TArray<int32> Final;
    if (!Terrain || !IsSandbox(Terrain->GetWorld()))
    {
        Result.Error = TEXT("Landscape writes require an isolated temporary editor world.");
    }
    else if (LayeredSamples(Terrain, Quads, Origin, CellCm, Expected, Proposed, LayerGuid, Source, Final, Result))
    {
        WriteRegions(Terrain, Quads, CellCm, LayerGuid, Source, Proposed, Final, Result);
    }
    return Result;
}

FALCTTerrainResult UALCTTerrain::InspectLayeredTerrain(ALandscape* Terrain, FIntPoint Quads,
    FVector Origin, double CellCm, const TArray<int32>& Expected, const TArray<int32>& Proposed,
    const TArray<FIntPoint>& CollisionPoints)
{
    FALCTTerrainResult Result;
    FGuid LayerGuid;
    TArray<uint16> Source;
    TArray<int32> Final;
    if (!LayeredSamples(Terrain, Quads, Origin, CellCm, Expected, Proposed, LayerGuid, Source, Final, Result))
    {
        return Result;
    }
    for (const FIntPoint& XY : CollisionPoints)
    {
        if (XY.X < 0 || XY.Y < 0 || XY.X > Quads.X || XY.Y > Quads.Y)
        {
            Result.Error = TEXT("Collision sample lies outside the Landscape.");
            return Result;
        }
        const FVector Point = Origin + FVector(XY.X * CellCm, XY.Y * CellCm,
            Final[XY.Y * (Quads.X + 1) + XY.X] - 32768);
        const TOptional<float> Height = Terrain->GetHeightAtLocation(Point);
        if (!Height.IsSet() || FMath::Abs(Point.Z - Height.GetValue()) > 1.1)
        {
            Result.Error = FString::Printf(TEXT("Landscape collision differs at %s."), *Point.ToString());
            return Result;
        }
        Result.MaxCollisionErrorCm = FMath::Max(Result.MaxCollisionErrorCm, FMath::Abs(Point.Z - Height.GetValue()));
        ++Result.CollisionSamples;
    }
    return Result;
}

FALCTTerrainResult UALCTTerrain::CheckTerrain(ALandscape* Terrain, FIntPoint Quads,
    FVector Origin, double CellCm, const TArray<int32>& Samples, const TArray<FVector>& ExpectedCollision)
{
    FALCTTerrainResult Result;
    FGuid LayerGuid;
    TArray<uint16> Source;
    TArray<uint16> Combined;
    if (!ReadGrid(Terrain, Quads, Origin, CellCm, Samples, LayerGuid, Source, Combined, Result.Error))
    {
        return Result;
    }
    for (int32 Index = 0; Index < Samples.Num(); ++Index)
    {
        if (Samples[Index] != Source[Index] || Samples[Index] != Combined[Index])
        {
            Result.Error = FString::Printf(TEXT("Height sample %d differs (source %d, final %d, expected %d)."),
                Index, Source[Index], Combined[Index], Samples[Index]);
            return Result;
        }
    }
    for (const FVector& Point : ExpectedCollision)
    {
        const TOptional<float> Height = Terrain->GetHeightAtLocation(Point);
        if (!Height.IsSet())
        {
            Result.Error = FString::Printf(TEXT("No Landscape collision at %s."), *Point.ToString());
            return Result;
        }
        const double ErrorCm = FMath::Abs(Point.Z - Height.GetValue());
        Result.MaxCollisionErrorCm = FMath::Max(Result.MaxCollisionErrorCm, ErrorCm);
        if (ErrorCm > 1.1)
        {
            Result.Error = FString::Printf(TEXT("Landscape collision at %s gives Z %.2f."),
                *Point.ToString(), Height.GetValue());
            return Result;
        }
        ++Result.CollisionSamples;
    }
    return Result;
}

bool UALCTTerrain::SetRoadSpline(AActor* Road, const TArray<FVector>& Points)
{
    if (!Road || !Road->GetRootComponent() || !IsSandbox(Road->GetWorld()) ||
        Points.Num() < 2 || Points.Num() > 4096)
    {
        return false;
    }
    USplineComponent* Spline = Road->FindComponentByClass<USplineComponent>();
    if (!Spline)
    {
        Spline = NewObject<USplineComponent>(Road, RoadSpline, RF_Transactional);
        Road->AddInstanceComponent(Spline);
        Spline->SetupAttachment(Road->GetRootComponent());
        Spline->RegisterComponent();
    }
    Spline->SetSplinePoints(Points, ESplineCoordinateSpace::World, false);
    for (int32 Index = 0; Index < Points.Num(); ++Index)
    {
        Spline->SetSplinePointType(Index, ESplinePointType::Linear, false);
    }
    Spline->UpdateSpline();
    return true;
}

AActor* UALCTTerrain::CreateInstanceGroup(UStaticMesh* Mesh, UMaterialInterface* Material,
    const TArray<FTransform>& Instances, bool bBlocking)
{
    UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
    if (!IsSandbox(World) || !Mesh || Instances.IsEmpty() || Instances.Num() > 20000 ||
        Instances.ContainsByPredicate([](const FTransform& Instance) { return Instance.ContainsNaN(); }))
    {
        return nullptr;
    }

    AActor* Actor = World->SpawnActor<AActor>();
    if (!Actor)
    {
        return nullptr;
    }
    UHierarchicalInstancedStaticMeshComponent* Group =
        NewObject<UHierarchicalInstancedStaticMeshComponent>(Actor, TEXT("BlockoutInstances"), RF_Transactional);
    Actor->AddInstanceComponent(Group);
    Actor->SetRootComponent(Group);
    Group->SetMobility(EComponentMobility::Static);
    Group->SetStaticMesh(Mesh);
    if (Material)
    {
        Group->SetMaterial(0, Material);
    }
    Group->SetCollisionProfileName(bBlocking ? TEXT("BlockAll") : TEXT("NoCollision"));
    Group->SetCanEverAffectNavigation(bBlocking);
    Group->RegisterComponent();
    Group->AddInstances(Instances, false, false, bBlocking);
    return Actor;
}
