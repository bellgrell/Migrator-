#include <QApplication>
#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QStringList>

#include "mainwindow.h"

int main(int argc, char** argv) {
  QApplication app(argc, argv);
  app.setApplicationName("MigratorQt");
  app.setApplicationDisplayName("Migrator Qt");

  // Development, portable and .app layouts keep config/ in different places.
  const QString base = QCoreApplication::applicationDirPath();
  const QStringList candidates = {base, base + "/..", base + "/../Resources",
                                  base + "/../../.."};
  for (const QString& candidate : candidates) {
    if (QFileInfo::exists(candidate + "/config/type_map.json")) {
      QDir::setCurrent(candidate);
      break;
    }
  }

  MainWindow w;
  w.resize(1120, 940);
  w.show();
  return app.exec();
}
