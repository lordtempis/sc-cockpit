using System;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

internal class Program
{
    private const string Exe = "SC-Cockpit-Windows-x64.exe";
    private static readonly byte[] Package = Encoding.UTF8.GetBytes("sample Windows package");
    private static readonly string Digest = "sha256:" + Convert.ToHexString(SHA256.HashData(Package));

    private sealed class Server : HttpMessageHandler
    {
        internal byte[] Body = Package;
        internal string Redirect = "https://release-assets.githubusercontent.com/fixture";
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var url = request.RequestUri;
            HttpResponseMessage response;
            if (url.AbsoluteUri == "https://api.github.com/repos/lordtempis/sc-cockpit/releases/latest")
            {
                var metadata = new { tag_name = "v1.10.0", draft = false, prerelease = false,
                    assets = new[]{new { name = Exe, state = "uploaded", digest = Digest, size = Package.Length }} };
                response = new HttpResponseMessage(HttpStatusCode.OK) {
                    Content = new StringContent(System.Text.Json.JsonSerializer.Serialize(metadata)) };
            }
            else if (url.AbsoluteUri == "https://github.com/lordtempis/sc-cockpit/releases/download/v1.10.0/" + Exe)
            {
                response = new HttpResponseMessage(HttpStatusCode.Found);
                response.Headers.Location = new Uri(Redirect);
            }
            else if (url.Host == "release-assets.githubusercontent.com")
                response = new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(Body) };
            else throw new Exception("Unexpected HTTP request " + url.Host);
            return Task.FromResult(response);
        }
    }

    private static void Check(bool ok) { if (!ok) throw new Exception("Update check assertion failed."); }

    private static async Task Reject(Func<Task> run)
    {
        try { await run(); }
        catch (InvalidDataException) { return; }
        throw new Exception("Expected rejection");
    }

    public static async Task Main()
    {
        var server = new Server();
        using var client = new HttpClient(server);
        var release = await Updates.Latest(client, CancellationToken.None);
        Check(Updates.Select(release, "1.9.0").Name == Exe);
        Check(Updates.Select(release, "1.10.0-beta.1") != null);
        Check(Updates.Select(release, "1.10.0") == null);
        Check(Updates.Select(release, "1.11.0-beta.1") == null);
        string folder = Directory.CreateTempSubdirectory().FullName;
        try
        {
            Task<string> Download() => Updates.Download(client, release, "1.2.0", folder, CancellationToken.None);
            string file = await Download();
            Check(File.ReadAllBytes(file).SequenceEqual(Package));
            Check(await Download() == file);
            server.Body = new byte[Package.Length];
            await Reject(Download);
            server.Body = new byte[Package.Length - 1];
            await Reject(Download);
            server.Body = new byte[Package.Length + 1];
            await Reject(Download);
            server.Redirect = "https://example.org/unexpected";
            await Reject(Download);
            Check(File.ReadAllBytes(file).SequenceEqual(Package));
            Check(Directory.GetFiles(folder, "*.part", SearchOption.AllDirectories).Length == 0);
            release.Assets[0].Name = "SC-Cockpit-1.10.0-Windows-x64.zip";
            Check(Updates.Select(release, "1.0").Name.EndsWith(".zip"));
            release.Assets[0].Digest = null;
            await Reject(Download);
            release.Prerelease = true;
            await Reject(Download);
        }
        finally { Directory.Delete(folder, true); }
        Console.WriteLine("Passed version, release selection, download, integrity, redirect and cleanup checks.");
    }
}
