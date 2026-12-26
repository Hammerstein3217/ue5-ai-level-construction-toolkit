#pragma once
#include "LiveJson.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "ImageUtils.h"
#include "UObject/StrongObjectPtr.h"

namespace Live
{
// A component in the transient package never enters the outliner or the level package.
inline Obj Capture(UWorld* World, const Obj& Request, const FString& Path)
{
    FVector Eye, Aim;
    double Angle=0;
    if (!ReadVec(Request,TEXT("eye"),Eye) || !ReadVec(Request,TEXT("aim"),Aim) || Eye.Equals(Aim,0.1) ||
        !Request->TryGetNumberField(TEXT("fov"),Angle) || !(Angle>=20 && Angle<=140))
        return Result(TEXT("Invalid camera or field of view"));
    if (!FApp::CanEverRender() || !World->Scene) return Result(TEXT("Renderer unavailable"));
    constexpr int32 Width=1280, Height=720;
    TStrongObjectPtr<UTextureRenderTarget2D> RT(NewObject<UTextureRenderTarget2D>(GetTransientPackage(), NAME_None, RF_Transient));
    RT->ClearColor=FLinearColor::Black;
    RT->InitCustomFormat(Width,Height,PF_B8G8R8A8,false);
    RT->UpdateResourceImmediate(true);
    TStrongObjectPtr<USceneCaptureComponent2D> Cam(NewObject<USceneCaptureComponent2D>(GetTransientPackage(),NAME_None,RF_Transient));
    Cam->bCaptureEveryFrame=false;
    Cam->bCaptureOnMovement=false;
    Cam->CaptureSource=ESceneCaptureSource::SCS_FinalColorLDR;
    Cam->TextureTarget=RT.Get();
    Cam->FOVAngle=static_cast<float>(Angle);
    Cam->SetWorldLocationAndRotation(Eye,(Aim-Eye).Rotation());
    bool Unlit=false;
    Request->TryGetBoolField(TEXT("unlit"),Unlit);
    Cam->RegisterComponentWithWorld(World);
    // RegisterComponent resets flags from the class defaults in UE 5.8.
    Cam->ShowFlags.SetMotionBlur(false);
    if (Unlit) Cam->ShowFlags.SetLighting(false);
    Cam->CaptureScene();
    TArray<FColor> Pixels;
    const bool Ok=RT->GameThread_GetRenderTargetResource()->ReadPixels(Pixels);
    Cam->UnregisterComponent();
    Cam->TextureTarget=nullptr;
    RT->ReleaseResource();
    if (!Ok || Pixels.Num()!=Width*Height) return Result(TEXT("Readback failed"));
    for (FColor& Pixel : Pixels) Pixel.A=255;
    TArray64<uint8> Buffer;
    FImageUtils::PNGCompressImageArray(Width,Height,Pixels,Buffer);
    if (Buffer.IsEmpty() || !FFileHelper::SaveArrayToFile(Buffer,*Path)) return Result(TEXT("PNG write failed"));
    Obj Reply=Result();
    Reply->SetStringField(TEXT("image"),FPaths::GetCleanFilename(Path));
    return Reply;
}
}
