; Inno Setup 7. Папки указаны относительно этого файла.
#define Product "SW XML Editor"
#define AppExe "SWXmlEditor.exe"
#define Payload "..\dist\SWXmlEditor"
#define Art "..\build\installer"
#define Version GetFileProductVersionString(Payload + "\" + AppExe)
#if Version == ""
  #error Build SWXmlEditor.exe with application.spec first
#endif

[Setup]
; Не менять AppId при выпуске обновлений.
AppId=Vortex845.StormworksXMLEditor
AppName={#Product}
AppVersion={#Version}
AppPublisher=Vortex845
AppPublisherURL=https://github.com/vortex845/stormworks-xml-editor
AppUpdatesURL=https://github.com/vortex845/stormworks-xml-editor/releases
VersionInfoVersion={#Version}.0
VersionInfoProductName={#Product}
VersionInfoDescription={#Product} Setup
VersionInfoProductVersion={#Version}.0
DefaultDirName={localappdata}\Programs\{#Product}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UsePreviousAppDir=yes
UsePreviousLanguage=yes
UsePreviousTasks=yes
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=yes
ShowLanguageDialog=yes
UninstallDisplayName={#Product}
UninstallDisplayIcon={app}\{#AppExe}
CloseApplications=yes
RestartApplications=no
SetupIconFile={#Art}\installer.ico
WizardStyle=modern windows11 hidebevels
WizardBackColor=#F3EBDD
WizardBackImageFile=..\assets\images\background.png
WizardBackImageOpacity=52
WizardImageFile={#Art}\wizard.png
WizardSmallImageFile={#Art}\header.png
OutputDir=..\dist
OutputBaseFilename=SWXmlEditor-Setup-{#Version}
Compression=lzma2
SolidCompression=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"
Name: "zh_CN"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
Name: "zh_TW"; MessagesFile: "compiler:Languages\ChineseTraditional.isl"

[Messages]
en.WelcomeLabel1=Welcome to [name]
en.WelcomeLabel2=Edit Stormworks vehicles, preview them in 3D and work directly with XML.%n%nSetup will install [name/ver] for your Windows account. You can choose the folder and shortcuts in the next steps.
ru.WelcomeLabel1=Добро пожаловать в [name]
ru.WelcomeLabel2=Редактируйте транспорт Stormworks, просматривайте его в 3D и работайте с XML напрямую.%n%nМастер установит [name/ver] для вашей учётной записи Windows. На следующих шагах вы сможете выбрать папку и ярлыки.
de.WelcomeLabel1=Willkommen bei [name]
de.WelcomeLabel2=Bearbeiten Sie Stormworks-Fahrzeuge, betrachten Sie sie in 3D und arbeiten Sie direkt mit XML.%n%n[name/ver] wird für Ihr Windows-Konto installiert. Wählen Sie als Nächstes den Ordner und die Verknüpfungen aus.
es.WelcomeLabel1=Te damos la bienvenida a [name]
es.WelcomeLabel2=Edita vehículos de Stormworks, visualízalos en 3D y trabaja directamente con XML.%n%nSe instalará [name/ver] para tu cuenta de Windows. En los siguientes pasos podrás elegir la carpeta y los accesos directos.
fr.WelcomeLabel1=Bienvenue dans [name]
fr.WelcomeLabel2=Modifiez vos véhicules Stormworks, visualisez-les en 3D et travaillez directement sur le XML.%n%n[name/ver] sera installé pour votre compte Windows. Vous pourrez ensuite choisir le dossier et les raccourcis.
ja.WelcomeLabel1=[name] へようこそ
ja.WelcomeLabel2=Stormworks の乗り物を編集し、3D で確認できます。XML の直接編集にも対応しています。%n%nお使いの Windows アカウントに [name/ver] をインストールします。次の手順でインストール先とショートカットを選べます。
zh_CN.WelcomeLabel1=欢迎使用 [name]
zh_CN.WelcomeLabel2=编辑 Stormworks 载具，查看 3D 预览，直接修改 XML。%n%n安装程序将为当前 Windows 账户安装 [name/ver]。接下来可以选择安装文件夹和快捷方式。
zh_TW.WelcomeLabel1=歡迎使用 [name]
zh_TW.WelcomeLabel2=編輯 Stormworks 載具，查看 3D 預覽，直接修改 XML。%n%n安裝程式將為目前的 Windows 帳戶安裝 [name/ver]。接下來可以選擇安裝資料夾和捷徑。

[CustomMessages]
en.DesktopLink=Create a desktop shortcut
en.MenuLink=Add a shortcut to the Start menu
ru.DesktopLink=Создать ярлык на рабочем столе
ru.MenuLink=Создать ярлык в меню «Пуск»
de.DesktopLink=Verknüpfung auf dem Desktop erstellen
de.MenuLink=Verknüpfung im Startmenü erstellen
es.DesktopLink=Crear un acceso directo en el escritorio
es.MenuLink=Crear un acceso directo en el menú Inicio
fr.DesktopLink=Créer un raccourci sur le bureau
fr.MenuLink=Créer un raccourci dans le menu Démarrer
ja.DesktopLink=デスクトップにショートカットを作成する
ja.MenuLink=スタート メニューにショートカットを作成する
zh_CN.DesktopLink=创建桌面快捷方式
zh_CN.MenuLink=在“开始”菜单中创建快捷方式
zh_TW.DesktopLink=建立桌面捷徑
zh_TW.MenuLink=在「開始」功能表建立捷徑

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopLink}"
Name: "startmenuicon"; Description: "{cm:MenuLink}"

[Files]
Source: "{#Payload}\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Payload}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; QSettings читает это значение при первом запуске. Выбранный ранее язык сохраняется.
Root: HKCU; Subkey: "Software\Vortex845\StormworksXMLEditor"; ValueType: string; ValueName: "language"; ValueData: "{language}"; Flags: createvalueifdoesntexist

[InstallDelete]
; Если при обновлении флажок сняли, убираем только ярлык предыдущей установки.
Type: files; Name: "{userdesktop}\{#Product}.lnk"; Tasks: not desktopicon; Check: WasCreated('desktopicon')
Type: files; Name: "{userprograms}\{#Product}.lnk"; Tasks: not startmenuicon; Check: WasCreated('startmenuicon')

[Icons]
Name: "{userdesktop}\{#Product}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; AppUserModelID: "vortex845.stormworks.xmleditor"; Tasks: desktopicon
Name: "{userprograms}\{#Product}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; AppUserModelID: "vortex845.stormworks.xmleditor"; Tasks: startmenuicon

[Run]
Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#Product}}"; Flags: nowait postinstall skipifsilent

[Code]
function WasCreated(Task: String): Boolean;
begin
  Result := GetPreviousData(Task, '') = '1';
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'desktopicon', IntToStr(Ord(WizardIsTaskSelected('desktopicon'))));
  SetPreviousData(PreviousDataKey, 'startmenuicon', IntToStr(Ord(WizardIsTaskSelected('startmenuicon'))));
end;

procedure StyleHeading(LabelControl: TNewStaticText);
begin
  LabelControl.StyleElements := LabelControl.StyleElements - [seFont];
  LabelControl.Font.Color := StrToColor('#20583E');
end;

procedure InitializeWizard;
begin
  StyleHeading(WizardForm.WelcomeLabel1);
  StyleHeading(WizardForm.FinishedHeadingLabel);
  StyleHeading(WizardForm.PageNameLabel);
  WizardForm.TasksList.StyleElements := WizardForm.TasksList.StyleElements - [seClient, seFont];
  WizardForm.TasksList.Color := StrToColor('#FFF8EB');
  WizardForm.TasksList.Font.Color := StrToColor('#514638');
end;
