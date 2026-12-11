#include "ota_policy.h"
#include <cstdlib>
#include <iostream>
#include <string>

unsigned assertions=0;
void check(bool value) { ++assertions; if (!value) { std::cerr<<"FAIL assertion "<<assertions<<"\n"; std::exit(1); } }
int main() {
  for (const char *url:{"https://app.coreiot.io","https://app.coreiot.io:443","https://192.168.1.2:8443"}) check(ota_policy::origin(url));
  for (const char *url:{"http://app.coreiot.io","https://","https://user@host","https://host/path",
       "https://host?token=x","https://host#x","https://host:0","https://host:65536",
       "https://host:","https://host:abc","https://host..name","https://-host","https://host name","https://host/"})
    check(!ota_policy::origin(url));
  const std::string goodHash(64,'a');
  check(ota_policy::package("greenhouse-node2","greenhouse-node2","2.0.1",64,"SHA256",goodHash.c_str()));
  check(!ota_policy::package("node1","greenhouse-node2","2.0.1",64,"SHA256",goodHash.c_str()));
  check(!ota_policy::package("greenhouse-node2","greenhouse-node2","1.0.1",64,"SHA256",goodHash.c_str()));
  check(!ota_policy::package("greenhouse-node2","greenhouse-node2","",64,"SHA256",goodHash.c_str()));
  check(!ota_policy::package("greenhouse-node2","greenhouse-node2","2.0.1",31,"SHA256",goodHash.c_str()));
  check(!ota_policy::package("greenhouse-node2","greenhouse-node2","2.0.1",0x1E0001,"SHA256",goodHash.c_str()));
  check(!ota_policy::package("greenhouse-node2","greenhouse-node2","2.0.1",64,"MD5",goodHash.c_str()));
  check(!ota_policy::hash(std::string(64,'z').c_str())); check(!ota_policy::hash("abc"));
  uint8_t image[64]={0xE9};
  ota_policy::ImageGuard complete(64);
  check(complete.accept(image,32)); check(!complete.complete()); check(complete.accept(image+32,32)); check(complete.complete());
  ota_policy::ImageGuard truncated(64); check(truncated.accept(image,63)); check(!truncated.complete());
  ota_policy::ImageGuard oversized(32); check(!oversized.accept(image,33)); check(!oversized.complete());
  ota_policy::ImageGuard wrongMagic(64); image[0]=0; check(!wrongMagic.accept(image,64)); check(!wrongMagic.complete());
  image[0]=0xE9; check(!wrongMagic.accept(image,64)); // Failure cannot be reset by a later good chunk.
  ota_policy::ImageGuard nullData(64); check(!nullData.accept(nullptr,64)); check(!nullData.complete());
  std::cout<<"PASS: "<<assertions<<" native OTA policy/stream assertions\n";
}
