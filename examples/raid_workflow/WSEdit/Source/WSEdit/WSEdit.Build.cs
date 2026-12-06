using UnrealBuildTool;
public class WSEdit : ModuleRules {
 public WSEdit(ReadOnlyTargetRules Target) : base(Target) {
  PCHUsage=PCHUsageMode.UseExplicitOrSharedPCHs;
  PrivateDependencyModuleNames.AddRange(new[]{"Core","CoreUObject","Engine","UnrealEd","BlueprintGraph","Kismet","KismetCompiler","AssetRegistry","Json","UMG","UMGEditor","SlateCore"});
 }
}
