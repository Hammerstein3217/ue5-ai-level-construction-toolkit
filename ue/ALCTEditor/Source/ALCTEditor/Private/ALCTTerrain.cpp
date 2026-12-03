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
#include "Misc/PackageName.h"

namespace
{
constexpr int32 QuadsPerComponent = 63;
constexpr double VerticalScale = 128.0;
const FName TerrainLayer(TEXT("ALCT_Terrain"));
const FName TerrainTag(TEXT("alct:base:terrain"));
const FName RoadSpline(TEXT("ALCT_RoadCenterline"));

bool IsSandbox(const UWorld* World)
{
    return IsRunningCommandlet() && World && !World->IsPartitionedWorld() &&
        FPackageName::IsTempPackage(World->GetPackage()->GetName());
}

bool IsValidGrid(FIntPoint Quads, double CellCm, const TArray<int32>& Samples)
{
    return Quads.X >= 63 && Quads.X <= 252 && Quads.X % QuadsPerComponent == 0 &&
        Quads.Y >= 63 && Quads.Y <= 252 && Quads.Y % QuadsPerComponent == 0 &&
        FMath::IsFinite(CellCm) && CellCm >= 100 && CellCm <= 1000 &&
        Samples.Num() == (Quads.X + 1) * (Quads.Y + 1) &&
        !Samples.ContainsByPredicate([](int32 Value) { return Value < 0 || Value > 65535; });
}

bool ReadGrid(ALandscape* Terrain, FIntPoint Quads, const FVector& Origin, double CellCm,
    const TArray<int32>& Samples, FGuid& LayerGuid, TArray<uint16>& Source,
    TArray<uint16>& Combined, FString& Error)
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
        Extent.Max != Quads || Layers.Num() != 1 || Layers[0]->GetName() != TerrainLayer ||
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
        return Result;
    }
    if (!ReadGrid(Terrain, Quads, Origin, CellCm, Samples, LayerGuid, Source, Combined, Result.Error))
    {
        return Result;
    }
    if (Source != Combined)
    {
        Result.Error = TEXT("Stored landscape source and combined heights differ.");
        return Result;
    }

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
        if (!UpdateFinalComponent(Component, Quads, CellCm, Samples, Textures))
        {
            Result.Error = TEXT("Could not regenerate the owned Landscape heightmap tile.");
            return Result;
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
            return Result;
        }
        Collision->RecreateCollision();
        Component->MarkRenderStateDirty();
        ++Result.UpdatedComponents;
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
