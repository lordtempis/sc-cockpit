using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

internal static class Updates
{
    private const string Api = "https://api.github.com/repos/lordtempis/sc-cockpit/releases/latest";
    private const long MaxAssetSize = 512L * 1024 * 1024;

    internal static string InstalledVersion
    {
        get { return Assembly.GetExecutingAssembly().GetCustomAttribute<AssemblyInformationalVersionAttribute>().InformationalVersion; }
    }

    [DataContract]
    internal sealed class Release
    {
        [DataMember(Name = "tag_name", IsRequired = true)] internal string Tag { get; set; }
        [DataMember(Name = "draft", IsRequired = true)] internal bool Draft { get; set; }
        [DataMember(Name = "prerelease", IsRequired = true)] internal bool Prerelease { get; set; }
        [DataMember(Name = "assets", IsRequired = true)] internal Asset[] Assets { get; set; }
    }

    [DataContract]
    internal sealed class Asset
    {
        [DataMember(Name = "name")] internal string Name { get; set; }
        [DataMember(Name = "digest")] internal string Digest { get; set; }
        [DataMember(Name = "size")] internal long Size { get; set; }
        [DataMember(Name = "state")] internal string State { get; set; }
    }

    private static Version NumericVersion(string version)
    {
        string[] parts = version.Split('.');
        return new Version(parts.Length == 2 ? version + ".0" : version);
    }

    internal static Asset Select(Release release, string installed)
    {
        if (release == null || release.Draft || release.Prerelease || release.Tag == null ||
            !Regex.IsMatch(release.Tag, @"^v?[0-9]+\.[0-9]+(\.[0-9]+)?\z"))
            throw new InvalidDataException("GitHub did not return a stable version tag.");
        string numeric = release.Tag.TrimStart('v');
        var local = installed.Split(new char[]{'-'}, 2);
        int comparison = NumericVersion(numeric).CompareTo(NumericVersion(local[0]));
        if (comparison < 0 || (comparison == 0 && local.Length == 1)) return null;

        foreach (string name in new string[]{"SC-Cockpit-Windows-x64.exe", "SC-Cockpit-" + numeric + "-Windows-x64.zip", "SC-Cockpit-Windows-x64.zip"})
            foreach (Asset asset in release.Assets ?? new Asset[0])
                if (asset != null && asset.Name == name && asset.State == "uploaded" && asset.Size > 0 &&
                    asset.Size <= MaxAssetSize && Regex.IsMatch(asset.Digest ?? "", @"^sha256:[a-fA-F0-9]{64}\z"))
                    return asset;
        throw new InvalidDataException("The new release has no verifiable Windows x64 download.");
    }

    internal static HttpClient Client()
    {
        // .NET Framework applications built outside MSBuild can default to legacy TLS.
        ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
        var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false });
        client.DefaultRequestHeaders.UserAgent.ParseAdd("SC-Cockpit/" + InstalledVersion);
        client.Timeout = TimeSpan.FromSeconds(30);
        client.MaxResponseContentBufferSize = 2 * 1024 * 1024;
        return client;
    }

    internal static async Task<Release> Latest(HttpClient client, CancellationToken token)
    {
        using (var response = await client.GetAsync(Api, token).ConfigureAwait(false))
        {
            response.EnsureSuccessStatusCode();
            using (var stream = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
                return (Release)new DataContractJsonSerializer(typeof(Release)).ReadObject(stream);
        }
    }

    private static async Task<HttpResponseMessage> OpenAsset(HttpClient client, Uri url, CancellationToken token)
    {
        for (int i = 0; i < 5; i++)
        {
            var response = await client.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, token).ConfigureAwait(false);
            if (response.IsSuccessStatusCode) return response;
            using (response)
            {
                int status = (int)response.StatusCode;
                if (status < 300 || status >= 400) response.EnsureSuccessStatusCode();
                var location = response.Headers.Location;
                if (location == null) break;
                url = new Uri(url, location);
                if (url.Scheme != Uri.UriSchemeHttps || !url.IsDefaultPort || url.UserInfo.Length != 0 ||
                    !(url.Host == "github.com" || url.Host.EndsWith(".githubusercontent.com", StringComparison.OrdinalIgnoreCase)))
                    throw new InvalidDataException("Unexpected GitHub download location.");
            }
        }
        throw new InvalidDataException("GitHub did not return the release download.");
    }

    internal static async Task<string> Download(HttpClient client, Release release, string installed, string folder, CancellationToken token)
    {
        Asset asset = Select(release, installed);
        if (asset == null) throw new InvalidDataException("This build already includes that version.");
        var url = new Uri("https://github.com/lordtempis/sc-cockpit/releases/download/" + release.Tag + "/" + asset.Name);
        string directory = Path.Combine(folder, release.Tag);
        Directory.CreateDirectory(directory);
        string destination = Path.Combine(directory, asset.Name);
        string part = Path.Combine(directory, Guid.NewGuid().ToString("N") + ".part");
        try
        {
            using (var response = await OpenAsset(client, url, token).ConfigureAwait(false))
            using (var input = await response.Content.ReadAsStreamAsync().ConfigureAwait(false))
            using (var hash = SHA256.Create())
            using (var output = new FileStream(part, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                byte[] buffer = new byte[81920];
                long total = 0;
                int count;
                while ((count = await input.ReadAsync(buffer, 0, buffer.Length, token).ConfigureAwait(false)) > 0)
                {
                    total += count;
                    if (total > asset.Size) throw new InvalidDataException("Download exceeds the release size.");
                    hash.TransformBlock(buffer, 0, count, buffer, 0);
                    await output.WriteAsync(buffer, 0, count, token).ConfigureAwait(false);
                }
                hash.TransformFinalBlock(buffer, 0, 0);
                string actual = "sha256:" + BitConverter.ToString(hash.Hash).Replace("-", "");
                if (total != asset.Size || !actual.Equals(asset.Digest, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Download verification failed. Try again.");
            }
            token.ThrowIfCancellationRequested();
            if (File.Exists(destination)) File.Replace(part, destination, null);
            else File.Move(part, destination);
            return destination;
        }
        finally { if (File.Exists(part)) File.Delete(part); }
    }
}
