using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

internal static class StintAPPInstaller
{
    private const string AppId = "244210";
    private const string AppDirectory = "StintAppAutoStart";
    private const string InstallMarker = ".stintapp-v3-installed";
    private static readonly Assembly Package = Assembly.GetExecutingAssembly();
    private static TextBox installPath;
    private static Label status;

    private static readonly KeyValuePair<string, string>[] Files =
    {
        Pair("ac_bridge.py", "ac_bridge.py"),
        Pair("ac_shared_memory.py", "ac_shared_memory.py"),
        Pair("pitwall.html", "pitwall.html"),
        Pair("run_stintapp.bat", "run_stintapp.bat"),
        Pair("configure_local_server.ps1", "configure_local_server.ps1"),
        Pair("README.md", "StintAPP-README.md"),
        Pair("StartBridge.py", @"StintAPP\start_bridge.py"),
        Pair("StintHUD.manifest.ini", @"apps\lua\StintHUD\manifest.ini"),
        Pair("StintHUD.StintHUD.lua", @"apps\lua\StintHUD\StintHUD.lua"),
        Pair("StintAppAutoStart.py", @"apps\python\StintAppAutoStart\StintAppAutoStart.py")
    };

    [STAThread]
    private static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (args.Length == 2 && args[0].Equals("--install", StringComparison.OrdinalIgnoreCase))
        {
            try
            {
                var root = Path.GetFullPath(args[1].Trim().Trim('"'));
                if (!File.Exists(Path.Combine(root, "acs.exe")))
                    throw new InvalidOperationException("В выбранной папке не найден acs.exe.");
                Install(root);
                Environment.ExitCode = 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Ошибка установки StintAPP",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                Environment.ExitCode = 1;
            }
            return;
        }
        if (args.Length == 2 && args[0].Equals("--uninstall", StringComparison.OrdinalIgnoreCase))
        {
            try
            {
                var root = Path.GetFullPath(args[1].Trim().Trim('"'));
                if (!File.Exists(Path.Combine(root, "acs.exe")))
                    throw new InvalidOperationException("В выбранной папке не найден acs.exe.");
                Uninstall(root);
                Environment.ExitCode = 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message, "Ошибка удаления StintAPP",
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                Environment.ExitCode = 1;
            }
            return;
        }
        Application.Run(CreateWindow());
    }

    private static KeyValuePair<string, string> Pair(string resource, string destination)
    {
        return new KeyValuePair<string, string>(resource, destination);
    }

    private static Form CreateWindow()
    {
        var form = new Form
        {
            Text = "Установка StintAPP v3 для Assetto Corsa",
            Width = 650,
            Height = 310,
            MinimumSize = new System.Drawing.Size(650, 310),
            StartPosition = FormStartPosition.CenterScreen,
            FormBorderStyle = FormBorderStyle.FixedDialog,
            MaximizeBox = false
        };
        var title = new Label
        {
            Left = 20,
            Top = 18,
            Width = 590,
            Height = 35,
            Text = "StintAPP v3 — состав сессии AC и Pit Wall для OBS",
            Font = new System.Drawing.Font("Segoe UI", 11, System.Drawing.FontStyle.Bold)
        };
        var pathLabel = new Label { Left = 20, Top = 72, Width = 590, Height = 22, Text = "Папка Assetto Corsa:" };
        installPath = new TextBox { Left = 20, Top = 98, Width = 485, Height = 26 };
        var browse = new Button { Left = 515, Top = 96, Width = 95, Height = 30, Text = "Обзор..." };
        browse.Click += delegate
        {
            using (var dialog = new FolderBrowserDialog())
            {
                dialog.Description = "Выберите корневую папку Assetto Corsa, где находится acs.exe";
                dialog.SelectedPath = installPath.Text;
                if (dialog.ShowDialog(form) == DialogResult.OK)
                    installPath.Text = dialog.SelectedPath;
            }
        };
        var detected = DetectInstallations();
        if (detected.Count > 0)
            installPath.Text = detected[0];
        var hint = new Label
        {
            Left = 20,
            Top = 132,
            Width = 590,
            Height = 42,
            Text = detected.Count > 0
                ? "Путь найден через Steam. Если установок несколько, выберите нужную папку кнопкой «Обзор»."
                : "Steam-библиотека не найдена автоматически. Выберите папку AC вручную."
        };
        var details = new Label
        {
            Left = 20,
            Top = 174,
            Width = 590,
            Height = 48,
            Text = "В установщике есть Python 3.12, мост, HUD и Pit Wall с правилами гонок по времени и кругам.\r\n" +
                   "Для передачи машин откройте STINT / PIT WALL в CSP; удаление доступно этой кнопкой."
        };
        status = new Label { Left = 20, Top = 226, Width = 390, Height = 32, Text = "Готово к установке или удалению." };
        var install = new Button
        {
            Left = 425,
            Top = 222,
            Width = 110,
            Height = 38,
            Text = "Установить",
            DialogResult = DialogResult.None
        };
        install.Click += delegate
        {
            try
            {
                var root = Path.GetFullPath(installPath.Text.Trim().Trim('"'));
                if (!File.Exists(Path.Combine(root, "acs.exe")))
                    throw new InvalidOperationException("В выбранной папке не найден acs.exe. Выберите корень Assetto Corsa.");
                Install(root);
                status.Text = "Установка завершена.";
                MessageBox.Show(form,
                    "StintAPP v3 установлена.\r\n\r\n" +
                    "1. Перезапустите Assetto Corsa.\r\n" +
                    "2. Откройте Lua apps CSP и выберите STINT / PIT WALL для передачи всех машин; настройки — шестерёнка CSP.\r\n" +
                    "3. Мост запущен; откройте http://localhost:8765/ для Pit Wall.\r\n\r\n" +
                    "Мост также запускается при следующем входе в Windows и при старте Python-приложения StintAPP.",
                    "StintAPP v3 установлена", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                status.Text = "Установка не выполнена.";
                MessageBox.Show(form, ex.Message, "Ошибка установки", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        };
        var uninstall = new Button
        {
            Left = 545,
            Top = 222,
            Width = 85,
            Height = 38,
            Text = "Удалить",
            DialogResult = DialogResult.None
        };
        uninstall.Click += delegate
        {
            try
            {
                var root = Path.GetFullPath(installPath.Text.Trim().Trim('"'));
                if (!File.Exists(Path.Combine(root, "acs.exe")))
                    throw new InvalidOperationException("В выбранной папке не найден acs.exe. Выберите корень Assetto Corsa.");
                var answer = MessageBox.Show(form,
                    "Удалить StintAPP из выбранной папки Assetto Corsa?\r\n\r\n" +
                    "Будут удалены мост, HUD, Python runtime и ярлык автозапуска. " +
                    "Ранее заменённые файлы и настройки AC будут восстановлены. " +
                    "race.json, pitzone.json и журналы останутся на месте.",
                    "Удаление StintAPP v3", MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
                if (answer != DialogResult.Yes)
                    return;
                Uninstall(root);
                status.Text = "Удаление завершено.";
                MessageBox.Show(form, "StintAPP удалена. Пользовательские настройки и журналы сохранены.",
                    "StintAPP v3 удалена", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                status.Text = "Удаление не выполнено.";
                MessageBox.Show(form, ex.Message, "Ошибка удаления StintAPP", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        };
        form.Controls.AddRange(new Control[] { title, pathLabel, installPath, browse, hint, details, status, install, uninstall });
        form.AcceptButton = install;
        return form;
    }

    private static List<string> DetectInstallations()
    {
        var libraries = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        AddRegistryPath(libraries, Registry.CurrentUser, @"Software\Valve\Steam", "SteamPath");
        AddRegistryPath(libraries, Registry.LocalMachine, @"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath");
        AddRegistryPath(libraries, Registry.LocalMachine, @"SOFTWARE\Valve\Steam", "InstallPath");
        AddRegistryPath(libraries, Registry.CurrentUser, @"Software\Valve\Steam", "InstallPath");
        AddLibraryFolders(libraries);
        AddCandidate(libraries, Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86) + @"\Steam");
        AddCandidate(libraries, Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles) + @"\Steam");
        AddCandidate(libraries, @"C:\Steam");

        var results = new List<string>();
        foreach (var library in libraries)
        {
            var manifest = Path.Combine(library, "steamapps", "appmanifest_" + AppId + ".acf");
            if (File.Exists(manifest))
            {
                var text = File.ReadAllText(manifest);
                var installDir = Regex.Match(text, "\"installdir\"\\s+\"([^\"]+)\"", RegexOptions.IgnoreCase);
                if (installDir.Success)
                    AddInstall(results, Path.Combine(library, "steamapps", "common", installDir.Groups[1].Value));
            }
            AddInstall(results, Path.Combine(library, "steamapps", "common", "assettocorsa"));
        }
        return results;
    }

    private static void AddRegistryPath(HashSet<string> libraries, RegistryKey hive, string subkey, string value)
    {
        try
        {
            using (var key = hive.OpenSubKey(subkey))
            {
                var path = key == null ? null : key.GetValue(value) as string;
                if (!String.IsNullOrWhiteSpace(path))
                    AddCandidate(libraries, path.Replace('/', '\\'));
            }
        }
        catch (System.Security.SecurityException) { }
        catch (UnauthorizedAccessException) { }
    }

    private static void AddCandidate(HashSet<string> libraries, string path)
    {
        if (String.IsNullOrWhiteSpace(path))
            return;
        path = Environment.ExpandEnvironmentVariables(path.Trim().Trim('"'));
        libraries.Add(path);
        if (Path.GetFileName(path).Equals("steamapps", StringComparison.OrdinalIgnoreCase))
            libraries.Add(Directory.GetParent(path).FullName);
    }

    private static void AddLibraryFolders(HashSet<string> libraries)
    {
        foreach (var root in libraries.ToArray())
        {
            var file = Path.Combine(root, "steamapps", "libraryfolders.vdf");
            if (!File.Exists(file))
                continue;
            var text = File.ReadAllText(file);
            foreach (Match match in Regex.Matches(text, "\"path\"\\s+\"((?:\\\\.|[^\"])*)\"", RegexOptions.IgnoreCase))
            {
                var path = match.Groups[1].Value.Replace("\\\\", "\\").Replace("\\\"", "\"");
                AddCandidate(libraries, path);
            }
            foreach (Match match in Regex.Matches(text, "\"\\d+\"\\s+\"((?:[A-Za-z]:\\\\|\\\\\\\\)[^\"]+)\"", RegexOptions.IgnoreCase))
                AddCandidate(libraries, match.Groups[1].Value.Replace("\\\\", "\\"));
        }
    }

    private static void AddInstall(List<string> results, string path)
    {
        if (File.Exists(Path.Combine(path, "acs.exe")) &&
            !results.Contains(path, StringComparer.OrdinalIgnoreCase))
            results.Add(path);
    }

    private static void Install(string root)
    {
        var productRoot = Path.Combine(root, "StintAPP");
        Directory.CreateDirectory(productRoot);
        foreach (var file in Files)
            WriteResource(root, file.Key, file.Value);

        var runtimeRoot = Path.Combine(root, "StintAPP", "python");
        Directory.CreateDirectory(runtimeRoot);
        File.WriteAllText(Path.Combine(runtimeRoot, ".stintapp-runtime"),
            "Owned by StintAPP v3 installer.", new UTF8Encoding(false));
        var pythonExe = Path.Combine(runtimeRoot, "python.exe");
        var pythonDll = Path.Combine(runtimeRoot, "python312.dll");
        if (!File.Exists(pythonExe) || !File.Exists(pythonDll))
        {
            using (var stream = OpenResource("PythonRuntime.zip"))
            using (var archive = new ZipArchive(stream, ZipArchiveMode.Read))
            {
                foreach (var entry in archive.Entries)
                {
                    var target = Path.GetFullPath(Path.Combine(runtimeRoot, entry.FullName));
                    if (!target.StartsWith(runtimeRoot.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar,
                        StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("Некорректный путь в архиве встроенного Python.");
                    if (String.IsNullOrEmpty(entry.Name))
                    {
                        Directory.CreateDirectory(target);
                        continue;
                    }
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    using (var input = entry.Open())
                    using (var output = File.Create(target))
                        input.CopyTo(output);
                }
            }
            ConfigureEmbeddedPython(runtimeRoot);
        }
        EnablePythonApp(root);
        CreateStartupShortcut(root);
        StartBridge(root);
        File.WriteAllText(Path.Combine(productRoot, InstallMarker),
            "StintAPP v3 installation marker.", new UTF8Encoding(false));
        var legacyMarker = Path.Combine(productRoot, ".stintapp-v2-installed");
        if (File.Exists(legacyMarker))
            File.Delete(legacyMarker);
    }

    private static void StartBridge(string root)
    {
        var python = Path.Combine(root, "StintAPP", "python", "pythonw.exe");
        var launcher = Path.Combine(root, "StintAPP", "start_bridge.py");
        var start = new ProcessStartInfo
        {
            FileName = python,
            Arguments = "\"" + launcher + "\"",
            WorkingDirectory = root,
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden
        };
        using (Process.Start(start))
        {
        }
    }

    private static void Uninstall(string root)
    {
        var installMarker = Path.Combine(root, "StintAPP", InstallMarker);
        var legacyMarker = Path.Combine(root, "StintAPP", ".stintapp-v2-installed");
        if (!File.Exists(installMarker) && !File.Exists(legacyMarker))
            throw new InvalidOperationException("StintAPP v3 не отмечена как установленная в выбранной папке.");
        StopBridge(root);
        RestorePythonAppSettings(root);
        foreach (var file in Files.Reverse())
            RestoreOrDelete(Path.Combine(root, file.Value));

        var startupShortcut = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.Startup), "StintAPP.lnk");
        RemoveStartupShortcut(startupShortcut, root);

        var runtimeRoot = Path.Combine(root, "StintAPP", "python");
        var runtimeMarker = Path.Combine(runtimeRoot, ".stintapp-runtime");
        if (File.Exists(runtimeMarker))
        {
            File.Delete(runtimeMarker);
            Directory.Delete(runtimeRoot, true);
        }

        DeleteDirectoryIfEmpty(runtimeRoot);
        var pythonCache = Path.Combine(root, "apps", "python", AppDirectory, "__pycache__");
        if (Directory.Exists(pythonCache))
            Directory.Delete(pythonCache, true);
        DeleteDirectoryIfEmpty(Path.Combine(root, "apps", "lua", "StintHUD"));
        DeleteDirectoryIfEmpty(Path.Combine(root, "apps", "python", AppDirectory));
        File.Delete(installMarker);
        if (File.Exists(legacyMarker))
            File.Delete(legacyMarker);
        DeleteDirectoryIfEmpty(Path.Combine(root, "StintAPP"));
    }

    private static void StopBridge(string root)
    {
        var pythonExe = Path.GetFullPath(Path.Combine(root, "StintAPP", "python", "python.exe"));
        foreach (var process in System.Diagnostics.Process.GetProcessesByName("python"))
        {
            using (process)
            {
                string executable;
                try
                {
                    executable = process.MainModule.FileName;
                }
                catch (System.ComponentModel.Win32Exception)
                {
                    continue;
                }
                catch (InvalidOperationException)
                {
                    continue;
                }
                if (!String.Equals(Path.GetFullPath(executable), pythonExe,
                    StringComparison.OrdinalIgnoreCase))
                    continue;
                try
                {
                    process.Kill();
                    if (!process.WaitForExit(5000))
                        throw new IOException("Не удалось остановить StintAPP bridge. Закройте его вручную и повторите удаление.");
                }
                catch (InvalidOperationException)
                {
                }
            }
        }
    }

    private static void RestorePythonAppSettings(string root)
    {
        var config = Path.Combine(root, "cfg", "python.ini");
        var backup = config + ".stintapp.bak";
        if (!File.Exists(config))
        {
            if (File.Exists(backup))
                File.Move(backup, config);
            return;
        }

        var currentLines = File.ReadAllLines(config).ToList();
        var currentRange = FindSection(currentLines, AppDirectory.ToUpperInvariant());
        var insertionIndex = currentRange.Item1;
        if (currentRange.Item1 >= 0)
            currentLines.RemoveRange(currentRange.Item1, currentRange.Item2 - currentRange.Item1);

        var hadBackup = File.Exists(backup);
        if (hadBackup)
        {
            var originalLines = File.ReadAllLines(backup).ToList();
            var originalRange = FindSection(originalLines, AppDirectory.ToUpperInvariant());
            if (originalRange.Item1 >= 0)
            {
                if (insertionIndex < 0)
                    insertionIndex = Math.Min(originalRange.Item1, currentLines.Count);
                var originalSection = originalLines
                    .GetRange(originalRange.Item1, originalRange.Item2 - originalRange.Item1);
                currentLines.InsertRange(Math.Min(insertionIndex, currentLines.Count), originalSection);
            }
        }

        if (currentLines.Count == 0)
            File.Delete(config);
        else
            File.WriteAllLines(config, currentLines, new UTF8Encoding(false));
        if (hadBackup)
            File.Delete(backup);
    }

    private static Tuple<int, int> FindSection(List<string> lines, string name)
    {
        var start = lines.FindIndex(line => Regex.IsMatch(line,
            @"^\s*\[" + Regex.Escape(name) + @"\]\s*$", RegexOptions.IgnoreCase));
        if (start < 0)
            return Tuple.Create(-1, -1);
        var next = lines.FindIndex(start + 1, line => Regex.IsMatch(line, @"^\s*\[.+\]\s*$"));
        return Tuple.Create(start, next < 0 ? lines.Count : next);
    }

    private static void RestoreOrDelete(string path)
    {
        var backup = path + ".stintapp.bak";
        if (File.Exists(backup))
        {
            if (File.Exists(path))
                File.Delete(path);
            Directory.CreateDirectory(Path.GetDirectoryName(path));
            File.Move(backup, path);
        }
        else if (File.Exists(path))
        {
            File.Delete(path);
        }
    }

    private static void RemoveStartupShortcut(string path, string root)
    {
        var backup = path + ".stintapp.bak";
        if (File.Exists(backup) && IsStintAPPShortcut(backup, root))
        {
            if (File.Exists(path))
                File.Delete(path);
            File.Delete(backup);
            return;
        }
        RestoreOrDelete(path);
    }

    private static bool IsStintAPPShortcut(string path, string root)
    {
        var shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null)
            throw new InvalidOperationException("Windows Script Host is unavailable; cannot safely inspect the StintAPP shortcut backup.");
        var shell = Activator.CreateInstance(shellType);
        object shortcut = null;
        try
        {
            shortcut = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod,
                null, shell, new object[] { path });
            var shortcutType = shortcut.GetType();
            var target = shortcutType.InvokeMember("TargetPath", BindingFlags.GetProperty,
                null, shortcut, null) as string;
            var arguments = shortcutType.InvokeMember("Arguments", BindingFlags.GetProperty,
                null, shortcut, null) as string;
            var expectedTarget = Path.GetFullPath(Path.Combine(root, "StintAPP", "python", "pythonw.exe"));
            return !String.IsNullOrWhiteSpace(target)
                   && String.Equals(Path.GetFullPath(target), expectedTarget,
                       StringComparison.OrdinalIgnoreCase)
                   && (arguments ?? String.Empty).IndexOf("start_bridge.py", StringComparison.OrdinalIgnoreCase) >= 0;
        }
        finally
        {
            if (shortcut != null && System.Runtime.InteropServices.Marshal.IsComObject(shortcut))
                System.Runtime.InteropServices.Marshal.ReleaseComObject(shortcut);
            if (System.Runtime.InteropServices.Marshal.IsComObject(shell))
                System.Runtime.InteropServices.Marshal.ReleaseComObject(shell);
        }
    }

    private static void DeleteDirectoryIfEmpty(string path)
    {
        if (Directory.Exists(path) && !Directory.EnumerateFileSystemEntries(path).Any())
            Directory.Delete(path);
    }

    private static void WriteResource(string root, string resourceName, string relativePath)
    {
        var target = Path.Combine(root, relativePath);
        Directory.CreateDirectory(Path.GetDirectoryName(target));
        BackupExisting(target);
        using (var input = OpenResource(resourceName))
        using (var output = File.Create(target))
            input.CopyTo(output);
    }

    private static Stream OpenResource(string name)
    {
        var stream = Package.GetManifestResourceStream("StintAPP.Payload." + name);
        if (stream == null)
            throw new FileNotFoundException("В установщике отсутствует компонент " + name + ".");
        return stream;
    }

    private static void BackupExisting(string path)
    {
        if (!File.Exists(path))
            return;
        var backup = path + ".stintapp.bak";
        if (!File.Exists(backup))
            File.Copy(path, backup, false);
    }

    private static void ConfigureEmbeddedPython(string runtimeRoot)
    {
        var pth = Directory.GetFiles(runtimeRoot, "python*._pth").FirstOrDefault();
        if (pth == null)
            throw new FileNotFoundException("Встроенный Python не содержит файла python._pth.");
        var lines = File.ReadAllLines(pth).ToList();
        if (!lines.Any(line => line.Trim() == @"..\.."))
        {
            var importSite = lines.FindIndex(line => line.Trim() == "import site");
            if (importSite >= 0)
                lines.Insert(importSite, @"..\..");
            else
                lines.Add(@"..\..");
        }
        File.WriteAllLines(pth, lines, new UTF8Encoding(false));
    }

    private static void EnablePythonApp(string root)
    {
        var config = Path.Combine(root, "cfg", "python.ini");
        Directory.CreateDirectory(Path.GetDirectoryName(config));
        var lines = File.Exists(config) ? File.ReadAllLines(config).ToList() : new List<string>();
        var section = AppDirectory.ToUpperInvariant();
        var start = lines.FindIndex(line => Regex.IsMatch(line, @"^\s*\[" + section + @"\]\s*$",
            RegexOptions.IgnoreCase));
        var end = start < 0 ? -1 : lines.FindIndex(start + 1, line => Regex.IsMatch(line, @"^\s*\[.+\]\s*$"));
        if (start < 0)
        {
            if (lines.Count > 0 && !String.IsNullOrWhiteSpace(lines[lines.Count - 1]))
                lines.Add(String.Empty);
            lines.Add("[" + section + "]");
            lines.Add("ACTIVE=1");
        }
        else
        {
            if (end < 0)
                end = lines.Count;
            var active = lines.FindIndex(start + 1, end - start - 1,
                line => Regex.IsMatch(line, @"^\s*ACTIVE\s*=", RegexOptions.IgnoreCase));
            if (active >= 0)
                lines[active] = "ACTIVE=1";
            else
                lines.Insert(start + 1, "ACTIVE=1");
        }
        BackupExisting(config);
        File.WriteAllLines(config, lines, new UTF8Encoding(false));
    }

    private static void CreateStartupShortcut(string root)
    {
        var startup = Environment.GetFolderPath(Environment.SpecialFolder.Startup);
        Directory.CreateDirectory(startup);
        var shortcutPath = Path.Combine(startup, "StintAPP.lnk");
        BackupExisting(shortcutPath);
        var pythonw = Path.Combine(root, "StintAPP", "python", "pythonw.exe");
        var launcher = Path.Combine(root, "StintAPP", "start_bridge.py");
        var shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null)
            throw new InvalidOperationException("Windows Script Host is unavailable; cannot create the StintAPP startup shortcut.");
        var shell = Activator.CreateInstance(shellType);
        try
        {
            var shortcut = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod,
                null, shell, new object[] { shortcutPath });
            var shortcutType = shortcut.GetType();
            shortcutType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { pythonw });
            shortcutType.InvokeMember("Arguments", BindingFlags.SetProperty, null, shortcut,
                new object[] { "\"" + launcher + "\"" });
            shortcutType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { root });
            shortcutType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut,
                new object[] { "Start the StintAPP local telemetry bridge" });
            shortcutType.InvokeMember("WindowStyle", BindingFlags.SetProperty, null, shortcut, new object[] { 7 });
            shortcutType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
            if (System.Runtime.InteropServices.Marshal.IsComObject(shortcut))
                System.Runtime.InteropServices.Marshal.ReleaseComObject(shortcut);
        }
        finally
        {
            if (System.Runtime.InteropServices.Marshal.IsComObject(shell))
                System.Runtime.InteropServices.Marshal.ReleaseComObject(shell);
        }
    }
}
