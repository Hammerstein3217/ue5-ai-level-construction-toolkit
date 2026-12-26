using UnrealBuildTool;

public class ALCTLive : ModuleRules
{
    public ALCTLive(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PrivateDependencyModuleNames.AddRange(new[] {
            "Core", "CoreUObject", "Engine", "UnrealEd", "Json", "Slate", "SlateCore", "RenderCore", "AssetRegistry"
        });
    }
}
