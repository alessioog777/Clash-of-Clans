// Cocbot.exe: opens the window of the bot and keeps the bot up to date.
//
// Everything lives in %LOCALAPPDATA%\Cocbot (not beside the exe: OneDrive and long paths
// get in the way there): "runtime" (Python with its packages)
// and "bot" (the bot of one release: src, config, version.txt, and what belongs to this PC:
// config\local.toml, logs, captures). At every start, and whenever the bot's window ends with
// code 75, the newest release is looked up; each file is checked against the SHA-256 of the
// release before it is used. A version that ends with an error before its window has worked
// once is taken back. Without internet the installed version starts.
//
// A Windows program, so there is no console: Window.cs shows what is loaded and what went
// wrong. With arguments ("Cocbot.exe screen") it writes to the console it was started from
// and shows no window; nor does it with COCBOT_QUIET set (nobody is there who could click).
//
// Built by scripts/build_release.py with the C# compiler of the .NET Framework (C# 5).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Cocbot")]
[assembly: AssemblyVersion("1.0.0.0")]
// Another number here: every PC fetches this new exe with the next release.
[assembly: AssemblyFileVersion("1.1.0.0")]

static partial class Cocbot
{
    const string Releases = "https://github.com/alessioog777/Clash-of-Clans/releases/latest/download/";
    const int UpdateCode = 75;
    const int OtherPanelCode = 77; // only a window of the bot that is open already
    const int CrashSeconds = 30;
    const int OpenSeconds = 100; // for the window of the bot; the first time takes longest
    const string Starting = "Starting Cocbot ...";
    static readonly string Exe = Assembly.GetExecutingAssembly().Location;
    static readonly string Home = HomeFolder();
    static readonly string Bot = Path.Combine(Home, "bot");
    static readonly string Runtime = Path.Combine(Home, "runtime");
    static readonly string Old = Path.Combine(Home, "alt");
    static readonly string New = Path.Combine(Home, "neu");
    static readonly string OldRuntime = Path.Combine(Home, "runtime.alt");
    // The version that was taken back, also after a restart of this exe.
    static readonly string Bad = Path.Combine(Home, "startet-nicht.txt");
    // There while an installed version still has to show that it works: src/cocbot/app_run.py
    // deletes it once the page of the window is there. Inside: "runtime" with a new Python.
    static readonly string Fresh = Path.Combine(Home, "ungeprueft.txt");
    static readonly string[] Parts = { "src", "config" };
    // A version that could not be installed or did not start: not tried again by this exe.
    static string skip = "";
    static string problem = "";
    static bool newRuntime = false;
    static bool crashed; // Python ended with an error: the log says more
    static LoadWindow window; // null: only text
    static bool console;
    static readonly string LogFile = Path.Combine(Home, "start.log");

    static string HomeFolder()
    {
        string other = Environment.GetEnvironmentVariable("COCBOT_HOME"); // for tests
        if (!string.IsNullOrEmpty(other)) return other;
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Cocbot");
    }

    [STAThread]
    static int Main(string[] args)
    {
        // A new exe is started like this once before it takes the place of the old one.
        if (args.Length == 1 && args[0] == "--selbsttest") return 0;
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072; // TLS 1.2
        bool quiet = !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("COCBOT_QUIET"));
        if (args.Length > 0 || quiet)
        {
            console = args.Length > 0 && Native.JoinConsole();
            // The console of a user keeps its own code page.
            if (Console.IsOutputRedirected)
                Console.SetOut(new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true });
            // Ctrl+C belongs to the bot, which finishes cleanly.
            Console.CancelKeyPress += delegate(object s, ConsoleCancelEventArgs e) { e.Cancel = true; };
            return Run(args);
        }
        Native.SetProcessDPIAware();
        Application.EnableVisualStyles();
        window = new LoadWindow(Exe);
        int code = 1;
        Thread work = new Thread(delegate()
        {
            try { code = Run(args); }
            finally { window.Finish(); }
        });
        work.IsBackground = true;
        work.Start();
        Application.Run();
        return code;
    }

    static int Run(string[] args)
    {
        while (true)
        {
            string trouble;
            try { trouble = Work(args); }
            catch (Exception e)
            {
                trouble = Sentence("Cocbot cannot start: " + Loader.Reason(e));
                Log(e.ToString());
            }
            if (trouble == "") return 0;
            Log(trouble);
            if (window == null)
            {
                Console.WriteLine();
                Console.WriteLine(trouble);
                return 1;
            }
            if (!window.Ask(trouble, crashed ? LogFile : null)) return 1;
        }
    }

    // Until the bot's window is closed. The result says what went wrong, "" for nothing.
    static string Work(string[] args)
    {
        Directory.CreateDirectory(Home);
        skip = Read(Bad);
        problem = "";
        crashed = false;
        bool asked = false;
        if (window != null) window.Status(Starting, !File.Exists(Python()));
        while (true)
        {
            bool updated = Locked(Update);
            // Closed while loading. An update that is in place still has to show that it starts.
            if (Stopped() && !updated) return "";
            if (!File.Exists(Python()) || !Directory.Exists(Path.Combine(Bot, "src")))
                return Sentence("The bot could not be downloaded: "
                    + (problem == "" ? "Another copy of Cocbot is downloading right now" : problem));
            Stopwatch watch = Stopwatch.StartNew();
            // Asked for an update and got none: "*" keeps the window from asking again at once.
            int code = Start(args, asked && !updated ? "*" : skip);
            asked = code == UpdateCode;
            if (code == OtherPanelCode) return ""; // this version has not been tried
            // A command has no window to show: there the end or some time has to do.
            bool lasted = args.Length > 0 && (code == 0 || watch.Elapsed.TotalSeconds >= CrashSeconds);
            bool works = lasted || !File.Exists(Fresh);
            if (works) Locked(Settle);
            if (asked) continue;
            // A command may end with an error of its own: that counts only right after the update.
            if (code != 0 && !works && (updated || args.Length == 0) && Locked(TakeBack))
            {
                Say("The new version does not start. Going back to the one before.");
                continue;
            }
            if (code == 0) return "";
            crashed = true;
            if (window == null) return "The bot ended with an error (code " + code + ").";
            return "The bot ended with an error. Please try again. "
                + "If it happens again, send us this file.";
        }
    }

    static bool Stopped() { return window != null && window.Quit; }

    static string Sentence(string text)
    {
        return text.EndsWith("?") || text.EndsWith("!") || text.EndsWith(".") ? text : text + ".";
    }

    // One argument for a command line. Backslashes count there only before a quote, and each
    // of those has to be written twice.
    static string Quoted(string arg)
    {
        arg = Regex.Replace(arg, "(\\\\*)\"", "$1$1\\\"");
        return "\"" + Regex.Replace(arg, "(\\\\+)\\z", "$1$1") + "\"";
    }

    static void Say(string text)
    {
        if (window != null) window.Status(text, true);
        else Console.WriteLine(text);
        Log(text);
    }

    static void Log(string text)
    {
        try
        {
            if (File.Exists(LogFile) && new FileInfo(LogFile).Length > 200000) File.Delete(LogFile);
            File.AppendAllText(LogFile, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + text + "\r\n");
        }
        catch (Exception) { } // two at once, or no right to write: not worth an end
    }

    static string Python() { return Path.Combine(Runtime, "python.exe"); }

    static int Start(string[] args, string skipped)
    {
        StringBuilder line = new StringBuilder("-m cocbot");
        if (args.Length == 0) line.Append(" panel");
        foreach (string arg in args) line.Append(" ").Append(Quoted(arg));
        ProcessStartInfo info = new ProcessStartInfo(Python(), line.ToString());
        info.UseShellExecute = false;
        info.WorkingDirectory = Bot;
        info.EnvironmentVariables["COCBOT_LAUNCHER"] = "1";
        info.EnvironmentVariables["COCBOT_PROOF"] = Fresh;
        info.EnvironmentVariables["COCBOT_SKIP_UPDATE"] = skipped;
        info.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
        // Without a console here Windows would open one for Python. The empty input makes
        // .NET hand over the outputs of this program as well, wherever they go.
        info.CreateNoWindow = info.RedirectStandardInput = !console;
        if (args.Length == 0) return Panel(info);
        using (Process process = Process.Start(info))
        {
            if (!console) process.StandardInput.Close();
            process.WaitForExit();
            return process.ExitCode;
        }
    }

    // The window of the bot. What Python writes meanwhile matters only after an error.
    static int Panel(ProcessStartInfo info)
    {
        info.RedirectStandardOutput = info.RedirectStandardError = true;
        Queue<string> last = new Queue<string>();
        DataReceivedEventHandler keep = delegate(object s, DataReceivedEventArgs e)
        {
            if (e.Data == null) return;
            lock (last)
            {
                last.Enqueue(e.Data);
                if (last.Count > 40) last.Dequeue();
            }
        };
        if (window != null)
        {
            window.Quit = false;
            window.Status(Starting, false);
            Native.LetOthersInFront();
        }
        using (Process process = Process.Start(info))
        {
            process.StandardInput.Close();
            process.OutputDataReceived += keep;
            process.ErrorDataReceived += keep;
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            Stopwatch watch = Stopwatch.StartNew();
            bool shown = window == null;
            // Always with a time: without one .NET waits for everybody who has inherited the
            // outputs, and the bot may go on when its window is closed.
            while (!process.WaitForExit(shown ? int.MaxValue : 200))
            {
                if (shown || (watch.Elapsed.TotalSeconds < OpenSeconds && !Native.PanelOpen())) continue;
                window.Away();
                shown = true;
            }
            if (window != null) window.Quit = false; // closing it did not mean the bot
            int code = process.ExitCode;
            if (code == 0 || code == UpdateCode || code == OtherPanelCode) return code;
            Thread.Sleep(300); // the last lines are still on their way
            lock (last) Log("Code " + code + "\r\n" + string.Join("\r\n", last));
            return code;
        }
    }

    // One exe at a time changes the files of this folder.
    static bool Locked(Func<bool> work)
    {
        string name = "Local\\Cocbot-" + Hash(Encoding.UTF8.GetBytes(Home.ToLowerInvariant())).Substring(0, 16);
        using (Mutex mutex = new Mutex(false, name))
        {
            bool mine;
            try
            {
                Stopwatch watch = Stopwatch.StartNew();
                while (!(mine = mutex.WaitOne(200)))
                    if (watch.Elapsed.TotalMinutes >= 10 || Stopped()) break;
            }
            catch (AbandonedMutexException) { mine = true; }
            if (!mine) return false;
            try { return work(); }
            finally { mutex.ReleaseMutex(); }
        }
    }

    // Whether a bot started earlier still runs (its window may be closed meanwhile), or its
    // window is open: its files are not changed under it.
    static bool InUse()
    {
        string logs = Path.Combine(Bot, "logs");
        return Held(Path.Combine(logs, "input.lock")) || Held(Path.Combine(logs, "window", "input.lock"));
    }

    // Each holds a lock on the first byte of its file, see src/cocbot/lock.py.
    static bool Held(string path)
    {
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
        if (InUse()) return false;
        string wanted = "";
        try
        {
            Dictionary<string, string> release = Manifest();
            wanted = release["version"];
            Renew(release);
            string stamp = Path.Combine(Runtime, "runtime.txt");
            if (File.Exists(Python()) && wanted == skip) return false;
            if (!File.Exists(Python()) || Read(stamp) != release["runtime_sha256"])
            {
                Say("One moment, getting everything the bot needs. This is rarely necessary.");
                Unpack(release["runtime"], release["runtime_sha256"]);
                Folder.Clear(OldRuntime);
                if (Directory.Exists(Runtime)) Folder.Move(Runtime, OldRuntime);
                Folder.Move(New, Runtime);
                File.WriteAllText(stamp, release["runtime_sha256"]);
                newRuntime = Directory.Exists(OldRuntime);
            }
            if (Read(Path.Combine(Bot, "version.txt")) == wanted || wanted == skip) return false;
            Say("Downloading version " + wanted + " ...");
            Unpack(release["app"], release["app_sha256"]);
            Install(wanted);
            Say("Version " + wanted + " is ready.");
            return true;
        }
        catch (Exception e)
        {
            // Offline, a broken download, a file in use: the installed version goes on.
            if (wanted != "") skip = wanted;
            problem = Loader.Reason(e);
            if (window == null) Console.WriteLine(Sentence("No update possible: " + problem));
            Log("No update possible: " + e);
            // Closed between the new Python and the new bot: back to the Python that fits.
            if (Stopped() && newRuntime && Directory.Exists(OldRuntime))
            {
                Folder.Clear(Runtime);
                Folder.Move(OldRuntime, Runtime);
                newRuntime = false;
            }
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
        Folder.Clear(Old);
        Directory.CreateDirectory(Old);
        Directory.CreateDirectory(Bot);
        string stamp = Path.Combine(Bot, "version.txt");
        if (File.Exists(stamp)) File.Copy(stamp, Path.Combine(Old, "version.txt"));
        foreach (string part in Parts)
            if (Directory.Exists(Path.Combine(Bot, part))) Folder.Move(Path.Combine(Bot, part), Path.Combine(Old, part));
        foreach (string part in Parts) Folder.Move(Path.Combine(New, part), Path.Combine(Bot, part));
        File.WriteAllText(Fresh, newRuntime ? "runtime" : "bot");
        File.WriteAllText(stamp, version);
        Folder.Clear(New);
    }

    // An installation that was cut off half way: the parts that are missing come back.
    static void Repair()
    {
        bool cut = false;
        foreach (string part in Parts)
            if (!Directory.Exists(Path.Combine(Bot, part)) && Directory.Exists(Path.Combine(Old, part))) cut = true;
        if (cut) Restore();
        if (!Directory.Exists(Runtime) && Directory.Exists(OldRuntime)) Folder.Move(OldRuntime, Runtime);
    }

    static bool TakeBack()
    {
        if (InUse() || !Directory.Exists(Path.Combine(Old, "src"))) return false;
        skip = Read(Path.Combine(Bot, "version.txt"));
        File.WriteAllText(Bad, skip);
        Restore();
        if ((newRuntime || Read(Fresh) == "runtime") && Directory.Exists(OldRuntime))
        {
            Folder.Clear(Runtime);
            Folder.Move(OldRuntime, Runtime);
        }
        newRuntime = false;
        File.Delete(Fresh);
        return true;
    }

    // The installed version works: the Python of the one before is not needed any more.
    static bool Settle()
    {
        newRuntime = false;
        File.Delete(Fresh);
        try { Folder.Clear(OldRuntime); }
        catch (Exception) { } // still in use: gone another time
        return true;
    }

    static void Restore()
    {
        foreach (string part in Parts)
        {
            if (!Directory.Exists(Path.Combine(Old, part))) continue;
            Folder.Clear(Path.Combine(Bot, part));
            Folder.Move(Path.Combine(Old, part), Path.Combine(Bot, part));
        }
        string stamp = Path.Combine(Old, "version.txt");
        if (File.Exists(stamp)) File.Copy(stamp, Path.Combine(Bot, "version.txt"), true);
    }

    static string Read(string path) { return File.Exists(path) ? File.ReadAllText(path).Trim() : ""; }
}
