#pragma once
#include "LiveJson.h"
#include "AssetRegistry/IAssetRegistry.h"
#include "Components/SkeletalMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "Animation/SkeletalMeshActor.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "IO/IoHash.h"
#include "PackageTools.h"
#include "Selection.h"
#include "UObject/PackageTrailer.h"
#include "Serialization/MemoryReader.h"
#include "UObject/Linker.h"
#include "UObject/PackageFileSummary.h"
#if PLATFORM_WINDOWS
#include "Windows/WindowsHWrapper.h"
#endif

namespace Live
{
inline FString FileDigest(const FString& Filename)
{
    return LexToString(FMD5Hash::HashFile(*Filename)).ToLower();
}

// Read trusted editor packages only. Never mount the staging directory or
// load a second copy of a mesh with the same object path into this world.
inline FString InspectMesh(const FString& Filename, const FString& Name, FString& Class, FString& Skeleton)
{
    TArray<uint8> Data;
    if (IFileManager::Get().FileSize(*Filename)>256LL*1024*1024 ||
        !FFileHelper::LoadFileToArray(Data,*Filename) || Data.Num()<256)
        return TEXT("missing, oversized or invalid mesh (limit 256 MiB)");
    FMemoryReader Ar(Data,true);
    FPackageFileSummary H;
    Ar << H;
    if (Ar.IsError() || !H.IsFileVersionValid() || H.Tag!=PACKAGE_FILE_TAG ||
        !H.PackageName.Equals(Name,ESearchCase::CaseSensitive) ||
        (H.GetPackageFlags() & (PKG_Cooked|PKG_ContainsMap|PKG_FilterEditorOnly)) ||
        H.AssetRegistryDataOffset<=0 || H.AssetRegistryDataOffset>=H.TotalHeaderSize ||
        H.TotalHeaderSize>=Data.Num() || H.GetFileVersionUE()!=GPackageFileUEVersion)
        return TEXT("expected an uncooked current-version package saved at the same /Game path");
    // SavePackage2 hashes the file with a zero hash field, excluding the trailer.
    const int64 End=H.PayloadTocOffset>0 ? H.PayloadTocOffset : Data.Num();
    const int64 Offset=H.GetSavedHashRelativeOffset();
    if (End>Data.Num() || End<H.TotalHeaderSize || Offset<0 || Offset+int64(sizeof(FIoHash))>End)
        return TEXT("invalid package offsets");
    FMemory::Memzero(Data.GetData()+Offset,sizeof(FIoHash));
    if (FIoHash::HashBuffer(Data.GetData(),End)!=H.GetSavedHash())
        return TEXT("package save hash mismatch");
    Ar.SetUEVer(H.GetFileVersionUE());
    if (H.PayloadTocOffset>0)
    {
        UE::FPackageTrailer Trailer;
        Ar.Seek(End);
        if (!Trailer.TryLoad(Ar) || Ar.IsError() || Trailer.GetTrailerLength()!=Data.Num()-End)
            return TEXT("invalid or incomplete package trailer");
    }
    Ar.Seek(H.AssetRegistryDataOffset);
    int64 Dependencies=0;
    UE::AssetRegistry::EReadPackageDataMainErrorCode Code;
    TArray<FAssetData*> Assets;
    const bool Ok=UE::AssetRegistry::ReadPackageDataMain(Ar,Name,H,Dependencies,Assets,Code);
    if (Ok && !Ar.IsError() && Assets.Num()==1 && Assets[0]->AssetName.ToString()==FPackageName::GetShortName(Name))
    {
        Class=Assets[0]->AssetClassPath.ToString();
        Assets[0]->GetTagValue(FName(TEXT("Skeleton")),Skeleton);
    }
    for (FAssetData* A:Assets) delete A;
    if (Class!=TEXT("/Script/Engine.StaticMesh") && Class!=TEXT("/Script/Engine.SkeletalMesh"))
        return TEXT("expected exactly one static or skeletal mesh");
    return {};
}

inline bool InstallFile(const FString& Source, const FString& Dest)
{
#if PLATFORM_WINDOWS
    // IFileManager::Move with overwrite can delete the destination first.
    return !!::MoveFileExW(*Source,*Dest,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH);
#else
    return IFileManager::Get().Move(*Dest,*Source,true,false,false,true);
#endif
}

inline bool ReloadMesh(const FString& Name, const FString& Class, FText& Error)
{
    UPackage* Package=FindPackage(nullptr,*Name);
    if (!Package) return false;
    TArray<TWeakObjectPtr<UObject>> Actors, Components;
    GEditor->GetSelectedActors()->GetSelectedObjects(Actors);
    GEditor->GetSelectedComponents()->GetSelectedObjects(Components);
    const bool Loaded=UPackageTools::ReloadPackages({Package},Error,EReloadPackagesInteractionMode::AssumeNegative);
    for (const auto& Weak : Actors)
        if (AActor* A=Cast<AActor>(Weak.Get())) GEditor->SelectActor(A,true,false,true);
    for (const auto& Weak : Components)
        if (UActorComponent* C=Cast<UActorComponent>(Weak.Get())) GEditor->SelectComponent(C,true,false,true);
    if (!Actors.IsEmpty() || !Components.IsEmpty()) GEditor->NoteSelectionChange();
    if (!Loaded) return false;
    UObject* NewAsset=FindObject<UObject>(nullptr,*(Name+TEXT(".")+FPackageName::GetShortName(Name)));
    return NewAsset && NewAsset->GetClass()->GetPathName()==Class;
}

inline Obj UpdateMesh(const Obj& R, const FString& Root, const FString& Id, const Values& Affected)
{
    const FString Name=Str(R,TEXT("package"));
    if (!Name.StartsWith(TEXT("/Game/"),ESearchCase::CaseSensitive) || !FPackageName::IsValidLongPackageName(Name))
        return Result(TEXT("expected a /Game package name"));
    FString Target=FPaths::ConvertRelativePathToFull(FPackageName::LongPackageNameToFilename(Name,TEXT(".uasset")));
    FPaths::MakePlatformFilename(Target);
    if (!FPaths::IsUnderDirectory(Target,FPaths::ConvertRelativePathToFull(FPaths::ProjectContentDir())))
        return Result(TEXT("only project Content is supported"));
    IFileManager& FM=IFileManager::Get();
    if (!FM.FileExists(*Target) || FM.IsReadOnly(*Target)) return Result(TEXT("target missing or read-only"));
    for (const TCHAR* Ext:{TEXT("uexp"),TEXT("ubulk"),TEXT("uptnl"),TEXT("upayload")})
        if (FM.FileExists(*FPaths::ChangeExtension(Target,Ext))) return Result(TEXT("split package unsupported"));
    const FString Input=Root/(Id+TEXT(".incoming"));
    FString Backup=Root/(Id+TEXT(".backup"));
    const FString Old=Str(R,TEXT("before")), Next=Str(R,TEXT("after"));
    if (Old.Len()!=32 || Next.Len()!=32 || FileDigest(Target)!=Old || FileDigest(Input)!=Next)
        return Result(TEXT("asset changed or staged file checksum mismatch"));
    FString Class, IncomingClass, Skeleton, IncomingSkeleton;
    FString Error=InspectMesh(Target,Name,Class,Skeleton);
    if (Error.IsEmpty()) Error=InspectMesh(Input,Name,IncomingClass,IncomingSkeleton);
    if (!Error.IsEmpty()) return Result(Error);
    if (Class!=IncomingClass || Skeleton!=IncomingSkeleton) return Result(TEXT("mesh type or skeleton differs"));
    UPackage* Package=FindPackage(nullptr,*Name);
    if (Package && Package->IsDirty()) return Result(TEXT("mesh has unsaved edits"));
    bool Preview=false;
    R->TryGetBoolField(TEXT("preview"),Preview);
    Obj O=Result();
    O->SetStringField(TEXT("package"),Name);
    O->SetStringField(TEXT("class"),Class);
    O->SetStringField(TEXT("before"),Old);
    O->SetStringField(TEXT("after"),Next);
    O->SetArrayField(TEXT("affected"),Affected);
    O->SetBoolField(TEXT("preview"),Preview);
    O->SetBoolField(TEXT("changed"),false);
    O->SetBoolField(TEXT("resets_editor_undo"),Package!=nullptr && Old!=Next);
    if (Preview || Old==Next) return O;

    if (Package)
    {
        Package->FullyLoad();
        if (Package->IsDirty()) return Result(TEXT("mesh became dirty during load"));
    }
    if (FM.Copy(*Backup,*Target,false,false)!=COPY_OK || FileDigest(Backup)!=Old || FileDigest(Target)!=Old)
        return Result(TEXT("could not make a verified backup or target changed"));
    O->SetStringField(TEXT("backup"),Backup);
    if (Package) ResetLoaders(Package);
    FString Staged=Input;
    FPaths::MakePlatformFilename(Staged);
    if (!InstallFile(Staged,Target)) return Result(TEXT("atomic replacement failed, check file lock and permissions"));
    FText Reason;
    if (FileDigest(Target)==Next && (!Package || ReloadMesh(Name,Class,Reason)))
    {
        O->SetBoolField(TEXT("changed"),true);
        O->SetBoolField(TEXT("reloaded"),Package!=nullptr);
        return O;
    }

    // Do not leave a failed reload installed. Keep the recovery copy intact.
    if (UPackage* Current=FindPackage(nullptr,*Name)) ResetLoaders(Current);
    FString Restore=Root/(Id+TEXT(".recovery"));
    FPaths::MakePlatformFilename(Restore);
    const bool Restored=FM.Copy(*Restore,*Backup,false,false)==COPY_OK && InstallFile(Restore,Target) && FileDigest(Target)==Old;
    FText RestoreError;
    O->SetBoolField(TEXT("ok"),false);
    O->SetBoolField(TEXT("restored"),Restored && (!Package || ReloadMesh(Name,Class,RestoreError)));
    O->SetStringField(TEXT("error"),TEXT("mesh reload failed: ")+Reason.ToString()+RestoreError.ToString());
    return O;
}
}
