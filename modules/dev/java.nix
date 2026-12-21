_: {
  flake.modules.nixos.dev-java = {pkgs, ...}: {
    environment.systemPackages = with pkgs; [
      jdk
      zulu17
      # JDK 11 needs gtk2 for its GTK look and feel. nixpkgs marks gtk2
      # broken ahead of removal, so drop the L&F dependencies; the toolchain
      # itself is unchanged.
      (zulu11.override {gtkSupport = false;})
      jre21_minimal
      gradle
      maven
      ant
      jdt-language-server
      checkstyle
      pmd
      jacoco
      groovy
      kotlin
      scala
      sbt
    ];

    environment.sessionVariables = {
      JAVA_HOME = "${pkgs.jdk}";
      JDK_HOME = "${pkgs.jdk}";
    };
  };
}
