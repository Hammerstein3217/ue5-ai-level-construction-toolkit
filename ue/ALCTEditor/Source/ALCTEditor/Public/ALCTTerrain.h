#pragma once

#include "Kismet/BlueprintFunctionLibrary.h"
#include "ALCTTerrain.generated.h"

class ALandscape;
class UMaterialInterface;
class UStaticMesh;

USTRUCT(BlueprintType)
struct FALCTTerrainResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    FString Error;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    int32 ChangedVertices = 0;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    int32 WrittenRegions = 0;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    int32 UpdatedComponents = 0;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    int32 CollisionSamples = 0;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    double MaxCollisionErrorCm = 0;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    int32 ManualVertices = 0;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    int32 OverlapVertices = 0;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    FString ManualSha1;
};

USTRUCT(BlueprintType)
struct FALCTTerrainSnapshot
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category = "ALCT") FString Error;
    UPROPERTY(BlueprintReadOnly, Category = "ALCT") FIntPoint Quads = FIntPoint::ZeroValue;
    UPROPERTY(BlueprintReadOnly, Category = "ALCT") FVector Origin = FVector::ZeroVector;
    UPROPERTY(BlueprintReadOnly, Category = "ALCT") double CellCm = 0;
    UPROPERTY(BlueprintReadOnly, Category = "ALCT") FString ManagedR16;
    UPROPERTY(BlueprintReadOnly, Category = "ALCT") FString ManualR16;
    UPROPERTY(BlueprintReadOnly, Category = "ALCT") FString SourceMode;
    UPROPERTY(BlueprintReadOnly, Category = "ALCT") double MaxQuantizationErrorCm = 0;
};

UCLASS()
class UALCTTerrain final : public UBlueprintFunctionLibrary
{
    GENERATED_BODY()

public:
    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static ALandscape* CreateTerrain(FIntPoint Quads, FVector Origin, double CellCm,
        const TArray<int32>& Samples, UMaterialInterface* Material);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static ALandscape* CreateLayeredTerrain(FIntPoint Quads, FVector Origin, double CellCm,
        const TArray<int32>& Samples, UMaterialInterface* Material);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static FALCTTerrainSnapshot ExportHeightmap(ALandscape* Terrain);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static FALCTTerrainResult RestoreManualHeightmap(ALandscape* Terrain, FIntPoint Quads, FVector Origin,
        double CellCm, const TArray<int32>& Managed, const TArray<int32>& Manual);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static FALCTTerrainResult UpdateTerrain(ALandscape* Terrain, FIntPoint Quads,
        FVector Origin, double CellCm, const TArray<int32>& Samples);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static FALCTTerrainResult CheckTerrain(ALandscape* Terrain, FIntPoint Quads,
        FVector Origin, double CellCm, const TArray<int32>& Samples,
        const TArray<FVector>& ExpectedCollision);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static FALCTTerrainResult InspectLayeredTerrain(ALandscape* Terrain, FIntPoint Quads,
        FVector Origin, double CellCm, const TArray<int32>& Expected, const TArray<int32>& Proposed,
        const TArray<FIntPoint>& CollisionPoints);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static FALCTTerrainResult UpdateLayeredTerrain(ALandscape* Terrain, FIntPoint Quads,
        FVector Origin, double CellCm, const TArray<int32>& Expected, const TArray<int32>& Proposed);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static bool SetRoadSpline(AActor* Road, const TArray<FVector>& Points);

    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static AActor* CreateInstanceGroup(UStaticMesh* Mesh, UMaterialInterface* Material,
        const TArray<FTransform>& Instances, bool bBlocking);
};
