using UnrealBuildTool;

public class ALCTEditor : ModuleRules
{
    public ALCTEditor(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine" });
        PrivateDependencyModuleNames.AddRange(new[] { "Foliage", "Landscape", "RHI", "UnrealEd" });
    }
}
