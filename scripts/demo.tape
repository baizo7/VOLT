# Charm VHS tape script to record a 30-second VOLT-AI 2.0 terminal demo GIF.
# Install VHS: winget install charmbracelet.vhs
# Run:         vhs scripts/demo.tape

Output assets/volt-demo.gif

Set Shell "powershell"
Set FontSize 15
Set Width 1200
Set Height 700
Set Theme "Catppuccin Mocha"
Set Padding 20

Type "volt --version"
Enter
Sleep 1.5s

Type "volt doctor"
Enter
Sleep 3s

Type 'volt agent --read-only "Inspect the project architecture and summarize key modules"'
Enter
Sleep 15s

Type "exit"
Enter
Sleep 1s
