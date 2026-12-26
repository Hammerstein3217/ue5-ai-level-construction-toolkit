#pragma once
#include "CoreMinimal.h"
#include "Dom/JsonObject.h"
#include "Serialization/JsonSerializer.h"
#include "Misc/FileHelper.h"
#include "HAL/FileManager.h"

namespace Live
{
using Obj = TSharedPtr<FJsonObject>;
using Values = TArray<TSharedPtr<FJsonValue>>;

inline Obj New() { return MakeShared<FJsonObject>(); }
inline FString Str(const Obj& O, const TCHAR* Key)
{
    FString S;
    if (O && O->HasTypedField<EJson::String>(Key)) O->TryGetStringField(Key, S);
    return S;
}
inline void Append(Values& V, const Obj& O) { V.Add(MakeShared<FJsonValueObject>(O)); }
inline void SetVec(Obj O, const TCHAR* Key, const FVector& P)
{
    Values V;
    for (double X : {P.X,P.Y,P.Z}) V.Add(MakeShared<FJsonValueNumber>(X));
    O->SetArrayField(Key, V);
}
inline bool ReadVec(const Obj& O, const TCHAR* Key, FVector& P, double Limit=1.e7)
{
    const Values* V = nullptr;
    if (!O->TryGetArrayField(Key, V) || V->Num()!=3) return false;
    for (int I=0; I<3; ++I)
    {
        double X;
        if ((*V)[I]->Type!=EJson::Number || !(*V)[I]->TryGetNumber(X) || !FMath::IsFinite(X) || FMath::Abs(X)>Limit) return false;
        P[I]=X;
    }
    return true;
}
inline FString Json(const Obj& O)
{
    FString S;
    FJsonSerializer::Serialize(O.ToSharedRef(),TJsonWriterFactory<TCHAR,TCondensedJsonPrintPolicy<TCHAR>>::Create(&S));
    return S;
}
inline Obj Read(const FString& Path)
{
    FString S;
    Obj O;
    if (IFileManager::Get().FileSize(*Path)>1024*1024 || !FFileHelper::LoadFileToString(S,*Path)) return nullptr;
    if (!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(S), O)) return nullptr;
    return O;
}
inline void Publish(const FString& Path, const Obj& O)
{
    const FString Tmp=Path+TEXT(".tmp");
    if (FFileHelper::SaveStringToFile(Json(O),*Tmp,FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM))
        IFileManager::Get().Move(*Path,*Tmp,true,false,false,true);
}
inline Obj Result(const FString& Error=FString())
{
    Obj O=New();
    O->SetBoolField(TEXT("ok"),Error.IsEmpty());
    if (!Error.IsEmpty()) O->SetStringField(TEXT("error"),Error);
    return O;
}
inline FString Guid() {return FGuid::NewGuid().ToString(EGuidFormats::Digits);}
}
