// Loads files of a release, and says in plain German why something did not work. The words of
// Windows (another language, or for experts) are only in start.log.
using System;
using System.ComponentModel;
using System.IO;
using System.Net;
using System.Threading;

// Its message is a German sentence for the user, without the full stop.
sealed class Trouble : Exception
{
    public Trouble(string reason) : base(reason) { }
}

static class Loader
{
    // No byte for so long: the connection is gone. A download may take as long as it needs.
    const int StallSeconds = 60;

    // `stop` is asked again and again, `progress` (may be null) gets the bytes so far and all.
    public static void Load(string address, string file, Func<bool> stop, Action<long, long> progress)
    {
        if (stop()) throw new Trouble("Cancelled");
        ManualResetEvent done = new ManualResetEvent(false);
        using (WebClient client = new WebClient())
        {
            long arrived = 0, total = -1, seen = 0;
            Exception error = null;
            client.DownloadProgressChanged += delegate(object s, DownloadProgressChangedEventArgs e)
            {
                Interlocked.Exchange(ref total, e.TotalBytesToReceive);
                Interlocked.Exchange(ref arrived, e.BytesReceived);
            };
            client.DownloadFileCompleted += delegate(object s, AsyncCompletedEventArgs e)
            {
                error = e.Error;
                done.Set();
            };
            client.DownloadFileAsync(new Uri(address), file);
            DateTime moved = DateTime.UtcNow;
            while (!done.WaitOne(100))
            {
                long now = Interlocked.Read(ref arrived);
                if (now != seen)
                {
                    seen = now;
                    moved = DateTime.UtcNow;
                    if (progress != null) progress(now, Interlocked.Read(ref total));
                }
                string reason = null;
                if (stop()) reason = "Cancelled";
                else if ((DateTime.UtcNow - moved).TotalSeconds > StallSeconds) reason = "The connection was lost";
                if (reason == null) continue;
                client.CancelAsync();
                done.WaitOne(10000); // the file is closed then
                throw new Trouble(reason);
            }
            if (error != null) throw error;
        }
    }

    public static string Reason(Exception e)
    {
        if (e is Trouble) return e.Message;
        for (Exception inner = e; inner != null; inner = inner.InnerException)
        {
            int code = inner.HResult & 0xFFFF;
            if (inner is IOException && (code == 112 || code == 39)) return "Your disk is full";
            if (inner is UnauthorizedAccessException) return "Windows does not let Cocbot write to its folder";
        }
        WebException web = e as WebException;
        if (web != null)
        {
            HttpWebResponse answer = web.Response as HttpWebResponse;
            if (answer != null) return "The server has a problem right now (code " + (int)answer.StatusCode + ")";
            if (web.Status == WebExceptionStatus.TrustFailure || web.Status == WebExceptionStatus.SecureChannelFailure)
                return "No secure connection. Are the date and time of this PC right?";
            return "No internet connection";
        }
        if (e is InvalidDataException) return "The download is damaged";
        if (e is IOException) return "Another program is using one of the files";
        return "Something unexpected went wrong";
    }
}
