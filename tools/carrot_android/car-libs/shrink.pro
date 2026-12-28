# Only drops code that nothing uses. Names stay as they are, so reports from a car can be read.
-dontobfuscate
-dontoptimize
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod,SourceFile,LineNumberTable
-keep class me.shind0.carrotweb.** { *; }
-dontwarn **
