// The other half of Cocbot.cs: the files of a release, and the exe that renews itself.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Threading;

static partial class Cocbot
{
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
            if (!Works(file)) return;
            // Beside the old one first: from there on it is two renames and nothing else.
            string beside = Exe + ".neu";
            File.Copy(file, beside, true);
            File.Delete(file);
            File.Move(Exe, kept);
            for (int tries = 0; ; tries++)
            {
                try { File.Move(tries < 5 ? beside : kept, Exe); return; }
                catch (Exception) { if (tries >= 40) throw; }
                Thread.Sleep(300);
            }
        }
        catch (Exception) { } // a folder without the right to write: the old one still works
    }

    static bool Works(string file)
    {
        ProcessStartInfo info = new ProcessStartInfo(file, "--selbsttest");
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        using (Process process = Process.Start(info))
            return process.WaitForExit(60000) && process.ExitCode == 0;
    }

    static string Source()
    {
        string other = Environment.GetEnvironmentVariable("COCBOT_RELEASES"); // for tests
        return string.IsNullOrEmpty(other) ? Releases : other;
    }

    static Dictionary<string, string> Manifest()
    {
        Dictionary<string, string> values = new Dictionary<string, string>();
        string file = Path.Combine(Home, "version.txt.laden");
        Loader.Load(Source() + "version.txt", file, Stopped, null);
        string text = File.ReadAllText(file);
        File.Delete(file);
        foreach (string line in text.Split('\n'))
        {
            int at = line.IndexOf('=');
            if (at > 0) values[line.Substring(0, at).Trim()] = line.Substring(at + 1).Trim();
        }
        foreach (string key in new[] { "version", "app", "app_sha256", "runtime", "runtime_sha256", "exe", "exe_sha256", "exe_version" })
            if (!values.ContainsKey(key)) throw new Trouble("The list of files is not complete");
        return values;
    }

    static string Fetch(string name, string sha256)
    {
        if (name != Path.GetFileName(name)) throw new Trouble("The list of files has a wrong name in it");
        string file = Path.Combine(Home, name + ".laden");
        Loader.Load(Source() + name, file, Stopped, delegate(long done, long all)
        {
            if (window != null) window.Progress(done, all);
        });
        if (Hash(File.ReadAllBytes(file)) != sha256)
        {
            File.Delete(file);
            Log("The checksum of " + name + " is wrong.");
            throw new Trouble("The download is damaged");
        }
        return file;
    }

    static void Unpack(string name, string sha256)
    {
        string file = Fetch(name, sha256);
        if (window != null) window.Status("One moment, unpacking the files ...", true);
        Folder.Clear(New);
        ZipFile.ExtractToDirectory(file, New);
        File.Delete(file);
    }

    static string Hash(byte[] data)
    {
        using (SHA256 sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
    }
}
