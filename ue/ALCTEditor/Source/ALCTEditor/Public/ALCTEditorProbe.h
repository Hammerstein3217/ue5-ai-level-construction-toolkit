#pragma once

#include "Kismet/BlueprintFunctionLibrary.h"
#include "ALCTEditorProbe.generated.h"

USTRUCT(BlueprintType)
struct FALCTProbeResult
{
    GENERATED_BODY()

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    FString LandscapeStatus;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    bool bLayerWriteReadback = false;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    bool bBaseLayerPreserved = false;

    UPROPERTY(BlueprintReadOnly, Category = "ALCT")
    bool bUndoRestoredActor = false;
};

UCLASS()
class UALCTEditorProbe final : public UBlueprintFunctionLibrary
{
    GENERATED_BODY()

public:
    // The probe creates ephemeral objects and accepts only a fresh editor sandbox world.
    UFUNCTION(BlueprintCallable, Category = "ALCT")
    static FALCTProbeResult ProbeTransientWorld();
};
