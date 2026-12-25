// Cocbot.exe: starts the control terminal of the bot and keeps the bot up to date.
//
// Everything lives in "Cocbot-Daten" beside the exe: "runtime" (Python with its packages)
// and "bot" (the bot of one release: src, config, version.txt, and what belongs to this PC:
// config\local.toml, logs, captures). At every start, and whenever the terminal ends with
// code 75, the newest release is looked up; each file is checked against the SHA-256 of the
// release before it is used. A version that ends with an error right after its update is
// taken back. Without internet the installed version starts.
//
// Built by scripts/build_release.py with the C# compiler of the .NET Framework (C# 5).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

[assembly: AssemblyTitle("Cocbot")]
[assembly: AssemblyVersion("1.0.0.0")]
// Another number here: every PC fetches this new exe with the next release.
[assembly: AssemblyFileVersion("1.0.0.0")]

static class Cocbot
{
    const string Releases = "https://github.com/alessioog777/Clash-of-Clans/releases/latest/download/";
    const int UpdateCode = 75;
    const int CrashSeconds = 30;
    static readonly string Exe = Assembly.GetExecutingAssembly().Location;
    static readonly string Home = Path.Combine(Path.GetDirectoryName(Exe), "Cocbot-Daten");
    static readonly string Bot = Path.Combine(Home, "bot");
    static readonly string Runtime = Path.Combine(Home, "runtime");
    static readonly string Old = Path.Combine(Home, "alt");
    static readonly string New = Path.Combine(Home, "neu");
    static readonly string[] Parts = { "src", "config" };
    // A version that could not be installed or did not start: not tried again by this exe.
    static string skip = "";

    static int Main(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        Console.Title = "Cocbot";
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072; // TLS 1.2
        // Ctrl+C belongs to the terminal of the bot, which asks before it leaves.
        Console.CancelKeyPress += delegate(object s, ConsoleCancelEventArgs e) { e.Cancel = true; };
        try
        {
            Directory.CreateDirectory(Home);
            while (true)
            {
                bool updated = Locked(Update);
                if (!File.Exists(Python()) || !Directory.Exists(Path.Combine(Bot, "src")))
                    return Fail("Der Bot konnte nicht geladen werden. Bitte die Internetverbindung prüfen und noch einmal starten.");
                Stopwatch watch = Stopwatch.StartNew();
                int code = Start(args);
                if (code == UpdateCode) continue;
                if (code != 0 && updated && watch.Elapsed.TotalSeconds < CrashSeconds && Locked(TakeBack))
                {
                    Console.WriteLine("Die neue Version startet nicht. Die vorherige läuft weiter.");
                    continue;
                }
                if (code != 0) return Fail("Der Bot wurde mit einem Fehler beendet (Code " + code + ").");
                return 0;
            }
        }
        catch (Exception e)
        {
            return Fail("Fehler: " + e.Message);
        }
    }

    static int Fail(string text)
    {
        Console.WriteLine();
        Console.WriteLine(text);
        if (!Console.IsInputRedirected)
        {
            Console.WriteLine("Zum Schließen eine Taste drücken.");
            Console.ReadKey(true);
        }
        return 1;
    }

    static string Python() { return Path.Combine(Runtime, "python.exe"); }

    static int Start(string[] args)
    {
        StringBuilder line = new StringBuilder("-m cocbot");
        if (args.Length == 0) line.Append(" panel");
        foreach (string arg in args) line.Append(" \"").Append(arg.Replace("\"", "\\\"")).Append("\"");
        ProcessStartInfo info = new ProcessStartInfo(Python(), line.ToString());
        info.UseShellExecute = false;
        info.WorkingDirectory = Bot;
        info.EnvironmentVariables["COCBOT_LAUNCHER"] = "1";
        info.EnvironmentVariables["COCBOT_SKIP_UPDATE"] = skip;
        info.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
        using (Process process = Process.Start(info))
        {
            process.WaitForExit();
            return process.ExitCode;
        }
    }

    // One exe at a time changes the files of this folder.
    static bool Locked(Func<bool> work)
    {
        string name = "Local\\Cocbot-" + Hash(Encoding.UTF8.GetBytes(Home.ToLowerInvariant())).Substring(0, 16);
        using (Mutex mutex = new Mutex(false, name))
        {
            bool mine;
            try { mine = mutex.WaitOne(TimeSpan.FromMinutes(10)); }
            catch (AbandonedMutexException) { mine = true; }
            if (!mine) return false;
            try { return work(); }
            finally { mutex.ReleaseMutex(); }
        }
    }

    // Whether a bot started earlier still runs (the terminal may be closed meanwhile): it
    // holds a lock on the first byte of this file, see src/cocbot/lock.py.
    static bool BotRuns()
    {
        string path = Path.Combine(Bot, "logs", "input.lock");
        if (!File.Exists(path)) return false;
        try
        {
            using (FileStream file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
                file.ReadByte();
            return false;
        }
        catch (IOException) { return true; }
        catch (UnauthorizedAccessException) { return true; }
    }

    static bool Update()
    {
        Repair();
        if (BotRuns()) return false;
        string wanted = "";
        try
        {
            Dictionary<string, string> release = Manifest();
            wanted = release["version"];
            Renew(release);
            string stamp = Path.Combine(Runtime, "runtime.txt");
            if (!File.Exists(Python()) || Read(stamp) != release["runtime_sha256"])
            {
                Console.WriteLine("Einen Moment, die Grundlage des Bots wird geladen (einmalig, etwa 80 MB) ...");
                Unpack(release["runtime"], release["runtime_sha256"]);
                Replace(Runtime, New, Path.Combine(Home, "runtime.alt"));
                File.WriteAllText(stamp, release["runtime_sha256"]);
            }
            if (Read(Path.Combine(Bot, "version.txt")) == wanted || wanted == skip) return false;
            Console.WriteLine("Neue Version " + wanted + " wird geladen ...");
            Unpack(release["app"], release["app_sha256"]);
            Install(wanted);
            Console.WriteLine("Version " + wanted + " ist bereit.");
            return true;
        }
        catch (Exception e)
        {
            // Offline, a broken download, a file in use: the installed version goes on.
            if (wanted != "") skip = wanted;
            Console.WriteLine("Kein Update möglich (" + e.Message + ").");
            Repair();
            return false;
        }
    }

    static void Install(string version)
    {
        string local = Path.Combine(Bot, "config", "local.toml");
        string given = Path.Combine(Path.GetDirectoryName(Exe), "local.toml");
        if (File.Exists(local)) File.Copy(local, Path.Combine(New, "config", "local.toml"), true);
        else if (File.Exists(given)) File.Copy(given, Path.Combine(New, "config", "local.toml"), true);
        Clear(Old);
        Directory.CreateDirectory(Old);
        Directory.CreateDirectory(Bot);
        string stamp = Path.Combine(Bot, "version.txt");
        if (File.Exists(stamp)) File.Copy(stamp, Path.Combine(Old, "version.txt"));
        foreach (string part in Parts)
            if (Directory.Exists(Path.Combine(Bot, part))) Move(Path.Combine(Bot, part), Path.Combine(Old, part));
        foreach (string part in Parts) Move(Path.Combine(New, part), Path.Combine(Bot, part));
        File.WriteAllText(stamp, version);
        Clear(New);
    }

    // An installation that was cut off half way: the parts that are missing come back.
    static void Repair()
    {
        bool cut = false;
        foreach (string part in Parts)
            if (!Directory.Exists(Path.Combine(Bot, part)) && Directory.Exists(Path.Combine(Old, part))) cut = true;
        if (cut) Restore();
        string kept = Path.Combine(Home, "runtime.alt");
        if (!Directory.Exists(Runtime) && Directory.Exists(kept)) Move(kept, Runtime);
    }

    static bool TakeBack()
    {
        if (BotRuns() || !Directory.Exists(Path.Combine(Old, "src"))) return false;
        skip = Read(Path.Combine(Bot, "version.txt"));
        Restore();
        return true;
    }

    static void Restore()
    {
        foreach (string part in Parts)
        {
            if (!Directory.Exists(Path.Combine(Old, part))) continue;
            Clear(Path.Combine(Bot, part));
            Move(Path.Combine(Old, part), Path.Combine(Bot, part));
        }
        string stamp = Path.Combine(Old, "version.txt");
        if (File.Exists(stamp)) File.Copy(stamp, Path.Combine(Bot, "version.txt"), true);
    }

    static void Replace(string target, string source, string kept)
    {
        Clear(kept);
        if (Directory.Exists(target)) Move(target, kept);
        Move(source, target);
        try { Clear(kept); }
        catch (Exception) { } // still in use: gone with the next update
    }

    // The exe itself: Windows lets a running program be renamed, the new one starts next time.
    static void Renew(Dictionary<string, string> release)
    {
        string kept = Exe + ".alt";
        try { if (File.Exists(kept)) File.Delete(kept); }
        catch (Exception) { return; }
        if (FileVersionInfo.GetVersionInfo(Exe).FileVersion == release["exe_version"]) return;
        try
        {
            string file = Fetch(release["exe"], release["exe_sha256"]);
            File.Move(Exe, kept);
            try { File.Move(file, Exe); }
            catch (Exception) { File.Move(kept, Exe); }
        }
        catch (Exception) { } // a folder without the right to write: the old one still works
    }

    static string Source()
    {
        string other = Environment.GetEnvironmentVariable("COCBOT_RELEASES"); // for tests
        return string.IsNullOrEmpty(other) ? Releases : other;
    }

    static Dictionary<string, string> Manifest()
    {
        Dictionary<string, string> values = new Dictionary<string, string>();
        string text;
        using (WebClient client = new WebClient()) text = client.DownloadString(Source() + "version.txt");
        foreach (string line in text.Split('\n'))
        {
            int at = line.IndexOf('=');
            if (at > 0) values[line.Substring(0, at).Trim()] = line.Substring(at + 1).Trim();
        }
        foreach (string key in new[] { "version", "app", "app_sha256", "runtime", "runtime_sha256", "exe", "exe_sha256", "exe_version" })
            if (!values.ContainsKey(key)) throw new InvalidDataException("Versionsdatei unvollständig");
        return values;
    }

    static string Fetch(string name, string sha256)
    {
        if (name != Path.GetFileName(name)) throw new InvalidDataException("falscher Dateiname");
        string file = Path.Combine(Home, name + ".laden");
        using (WebClient client = new WebClient()) client.DownloadFile(Source() + name, file);
        if (Hash(File.ReadAllBytes(file)) != sha256)
        {
            File.Delete(file);
            throw new InvalidDataException("die Prüfsumme von " + name + " stimmt nicht");
        }
        return file;
    }

    static void Unpack(string name, string sha256)
    {
        string file = Fetch(name, sha256);
        Clear(New);
        ZipFile.ExtractToDirectory(file, New);
        File.Delete(file);
    }

    static string Hash(byte[] data)
    {
        using (SHA256 sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
    }

    static string Read(string path) { return File.Exists(path) ? File.ReadAllText(path).Trim() : ""; }

    static void Clear(string folder)
    {
        for (int tries = 0; Directory.Exists(folder); tries++)
        {
            try { Directory.Delete(folder, true); }
            catch (Exception) { if (tries >= 10) throw; }
            Thread.Sleep(tries == 0 ? 20 : 300);
        }
    }

    // A virus scanner may hold a new file for a moment.
    static void Move(string from, string to)
    {
        for (int tries = 0; ; tries++)
        {
            try { Directory.Move(from, to); return; }
            catch (Exception) { if (tries >= 10) throw; }
            Thread.Sleep(300);
        }
    }
}
