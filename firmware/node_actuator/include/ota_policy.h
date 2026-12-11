#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

// Platform-independent checks also exercised by test/native_ota_policy.cpp.
namespace ota_policy {
constexpr uint32_t MAX_IMAGE_SIZE = 0x1E0000;
inline bool origin(const char *url) {
  if (!url || strncmp(url, "https://", 8)) return false;
  const char *host=url+8;
  if (!*host) return false;
  const char *colon=strchr(host,':');
  const char *end=colon ? colon : host+strlen(host);
  if (end==host || *host=='.' || *host=='-' || end[-1]=='.' || end[-1]=='-') return false;
  for (const char *p=host; p<end; ++p) {
    unsigned char c=*p;
    if (!((c>='a' && c<='z') || (c>='A' && c<='Z') ||
          (c>='0' && c<='9') || c=='.' || c=='-')) return false;
    if (c=='.' && p>host && p[-1]=='.') return false;
  }
  if (colon) {
    uint32_t port=0;
    if (!colon[1]) return false;
    for (const char *p=colon+1; *p; ++p) {
      if (*p<'0' || *p>'9') return false;
      port=port*10+(*p-'0'); if (port>65535) return false;
    }
    if (!port) return false;
  }
  return true;
}
inline bool hash(const char *value) {
  if (!value || strlen(value)!=64) return false;
  for (unsigned i=0; i<64; ++i) {
    char c=value[i];
    if (!((c>='0' && c<='9') || (c>='a' && c<='f') || (c>='A' && c<='F'))) return false;
  }
  return true;
}
inline bool package(const char *title, const char *expectedTitle, const char *version,
                    uint32_t size, const char *algorithm, const char *checksum) {
  return title && expectedTitle && !strcmp(title,expectedTitle) && version &&
    !strncmp(version,"2.",2) && strlen(version)<=64 && size>=32 && size<=MAX_IMAGE_SIZE &&
    algorithm && (!strcmp(algorithm,"SHA256") || !strcmp(algorithm,"SHA-256")) && hash(checksum);
}
class ImageGuard {
public:
  explicit ImageGuard(uint32_t expected): expected_(expected) {}
  bool accept(const uint8_t *data, size_t length) {
    if (failed_ || !data || length>expected_-received_ ||
        (received_==0 && length && data[0]!=0xE9)) { failed_=true; return false; }
    received_+=length; return true;
  }
  bool complete() const { return !failed_ && received_==expected_ && expected_>=32; }
  uint32_t received() const { return received_; }
private:
  uint32_t expected_, received_=0;
  bool failed_=false;
};
}
